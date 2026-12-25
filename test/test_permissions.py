"""Exercise Component and AccessPolicy compilation and API readback without a cluster."""
import json
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import yaml

from bootstrap import permissions, sync_access


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "portal/config"
TEMPLATES = ROOT / "grouper/templates"
API = "portal.syscall.io/v1alpha1"


def policy(name, target, **rules):
    ref = dict(group="portal.syscall.io", kind="Component", name=target)
    return dict(apiVersion=API, kind="AccessPolicy", metadata=dict(namespace="portal", name=name),
                spec=dict(targetRef=ref, **rules))


def application(client="test-forecast"):
    # Different kinds may use the same name in a namespace.
    component = dict(apiVersion=API, kind="Component",
                     metadata=dict(namespace="portal", name=client, annotations={}),
                     spec=dict(type="website", title="매출 예측", description="월 매출을 예측합니다.", icon="chart",
                               owner="employees", lifecycle="experimental"))
    rule = policy(client, client, application=dict(name="TestForecast", request=dict(approvers=["alice", "bob"])))
    return component, rule


def scim_properties(directories):
    rendered = sync_access.provisioning(directories, TEMPLATES)
    return dict(line.split(" = ", 1) for line in rendered.splitlines() if " = " in line)


class Permissions(unittest.TestCase):
    def setUp(self):
        data = permissions.load(CONFIG / "permissions.yaml")
        self.systems, self.policies, self.connections = data["systems"], data["policies"], data["connections"]
        self.app, self.rule = application()

    def spec(self, target, field):
        return next(p["spec"] for p in self.policies.values()
                    if p["spec"]["targetRef"]["name"] == target and field in p["spec"])

    def compile(self, *extra):
        return permissions.catalog([*self.systems.values(), *self.policies.values(), *self.connections.values(), *extra])

    def test_catalog_only_component_adds_no_access(self):
        before = self.compile()
        del self.app["metadata"]["annotations"]
        after = self.compile(self.app)
        self.assertEqual(permissions.render(after), permissions.render(before))
        self.assertEqual(after["applications"], before["applications"])
        entries = {item["metadata"]["name"]: item for item in permissions.backstage(after)}
        self.assertFalse(entries["test-forecast"]["metadata"].get("links"))

    def test_slack_membership_notifications_are_opt_in(self):
        original = ["access:Reporting", "access:VPN"]
        self.assertEqual(self.compile(self.app, self.rule)["slackGroups"], original)
        application = self.rule["spec"]["application"]
        notification = {"event": "MembershipChanged", "provider": "Slack"}
        application["notifications"] = [notification]
        changed = self.compile(self.app, self.rule)
        self.assertEqual(changed["slackGroups"], sorted([*original, "access:TestForecast"]))
        self.assertNotIn("notifications", permissions.render(changed)["requests"]["access:TestForecast"])
        for name in ("vpn", "reporting"):
            self.spec(name, "application")["application"]["notifications"] = []
        self.assertEqual(self.compile()["slackGroups"], [])
        self.assertEqual(sync_access.membership_filter([]), "false")
        self.assertEqual(sync_access.membership_filter(self.compile(self.app, self.rule)["slackGroups"]),
                         "event.groupName eq 'access:TestForecast'")
        application["notifications"] = [notification, notification]
        with self.assertRaisesRegex(ValueError, "distinct supported"):
            self.compile(self.app, self.rule)
        del application["notifications"]
        application["notifySlack"] = True
        self.assertEqual(self.compile(self.app, self.rule)["slackGroups"], ["access:TestForecast"])
        application["notifySlack"] = "false"
        with self.assertRaisesRegex(ValueError, "notifySlack"):
            self.compile(self.app, self.rule)

    def test_additional_policy_and_reviewer_changes_flow_to_grouper(self):
        before = self.compile()
        reviewers = ["hana.lee"]
        self.spec("grouper", "licenseOperators")["licenseOperators"] = reviewers
        self.spec("slack", "accountProvisioningGroup")["accountProvisioningGroup"] = "access:org:department-Data"
        seats = self.spec("chatgpt", "seats")["seats"]
        seats["request"]["approvers"] = reviewers
        seats["options"][0]["budget"] = 21474836
        display = self.systems["chatgpt"]["spec"]
        display["keywords"] = ["research", "시장 조사"]
        display["placeholder"] = "조사할 주제를 알려 주세요."
        display["url"] = "https://chat.example.org/workspace"
        self.app["spec"]["url"] = "https://forecast.example.org/view?region=apac"
        extra = dict(id="TestCosts", title="원가 조회", description="월별 원가를 확인합니다.",
                     request=dict(approvers=reviewers, eligible="access:org:department-Data"))
        after = self.compile(self.rule, self.app, policy("test-costs", "aws", permissions=[extra]))
        out = permissions.render(after)
        self.assertEqual(after["applications"].keys() - before["applications"].keys(), {"TestForecast"})
        expected = before["requests"].keys() | {"access:TestForecast", "access:aws:TestCosts"}
        self.assertEqual(out["requests"].keys(), expected)
        app = out["requests"]["access:TestForecast"]
        self.assertEqual((app["directoryGroup"], app["client"], app["icon"], app["targets"]),
                         ("Portal-TestForecast", "test-forecast", "chart", []))
        self.assertEqual(app["url"], self.app["spec"]["url"])
        grant = out["requests"]["access:aws:TestCosts"]
        self.assertEqual((grant["form"], grant["targets"], grant["eligible"]),
                         ("awsTestCosts", ["awsIamIdC"], extra["request"]["eligible"]))
        product = next(item for item in out["products"] if item["id"] == "chatgpt")
        self.assertEqual(product["keywords"], ["research", "시장 조사"])
        self.assertEqual(product["placeholder"], "조사할 주제를 알려 주세요.")
        self.assertEqual(product["url"], display["url"])
        self.assertEqual(product["seats"]["Enterprise"]["budget"], 21474836)
        for value in (grant["approvers"], product["approvers"], out["licenseOperators"]):
            self.assertEqual(value, reviewers)
        accounts = {item["id"]: item for item in out["automaticServices"]}
        self.assertEqual(accounts["slack"]["accountProvisioningGroup"], "access:org:department-Data")

    def test_account_provisioning_follows_a_policy_for_any_scim_component(self):
        name = self.app["metadata"]["name"]
        group = "access:org:department-Data"
        rule = policy(name, name, accountProvisioningGroup=group)
        with self.assertRaisesRegex(ValueError, "requires a distinct SCIM directory"):
            self.compile(self.app, rule)
        self.app["spec"].update(type="saas", scim={"provisioner": "forecastDirectory"})
        self.app["spec"]["url"] = "https://forecast.example.org/"
        result = permissions.render(self.compile(self.app, rule))
        accounts = {item["id"]: item for item in result["automaticServices"]}
        self.assertEqual(accounts[name]["accountProvisioningGroup"], group)
        self.assertEqual(accounts[name]["url"], self.app["spec"]["url"])
        self.assertEqual(result["directories"]["forecastDirectory"]["service"], name)

    def test_component_launch_url_must_be_absolute_https(self):
        for url in ("/report", "http://example.org/", "https:///report", "https://user@example.org/",
                    "https://example.org:70000/", "https://exa mple.org/", "https://example.org\\bad"):
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, r"test-forecast\.url"):
                self.app["spec"]["url"] = url
                self.compile(self.app, self.rule)

    def test_builtin_scim_workspaces_and_jobs_keep_their_identity(self):
        directories = self.compile()["directories"]
        props = scim_properties(directories)
        for service, target, label, workspace, full, step in (
            ("aws", "awsIamIdC", "IAM Identity Center", "c3c2b806-418b-4e41-8643-02427334327c", 6, 10),
            ("chatgpt", "chatgptDirectory", "ChatGPT Enterprise", "164c630f-4f2a-45e3-914f-e2b77be139a5", 37, 5),
            ("figma", "figmaDirectory", "Figma", "ef2c2c4f-1668-47ac-85a5-b5643fc951bc", 20, 12),
            ("slack", "slackDirectory", "Slack", "bd1c0add-d379-4390-97ce-7efb2ba359d2", 40, 0),
        ):
            with self.subTest(service=service):
                self.assertEqual(directories[target]["workspace"], workspace)
                self.assertEqual(directories[target]["directory"], label)
                self.assertEqual(props[f"grouper.wsBearerToken.{service}.endpoint"],
                                 f"https://scim.poc.localhost:8443/ws/{workspace}/scim/v2")
                self.assertEqual(props[f"provisioner.{target}.bearerTokenExternalSystemConfigId"], service)
                self.assertEqual(props[f"otherJob.provisioner_full_{target}.quartzCron"], f"{full} 0/5 * * * ?")
                self.assertEqual(props[f"changeLog.consumer.provisioner_incremental_{target}.quartzCron"],
                                 f"{step}/15 * * * * ?")
        self.assertEqual(props["grouper.wsBearerToken.aws.scimAwsIdentityCenter"], "true")
        self.assertEqual(props["provisioner.awsIamIdC.scimType"], "AWS")
        self.assertEqual(props["provisioner.awsIamIdC.scimMembershipBatchSize"], "100")
        self.assertEqual(props["provisioner.awsIamIdC.replaceMemberships"], "false")
        self.assertEqual(props["provisioner.awsIamIdC.selectMemberships"], "false")

    def test_scim_full_syncs_avoid_workflow_ticks_even_when_slots_are_reused(self):
        directories = self.compile()["directories"]
        for i in range(65):
            directories[f"extra{i}"] = dict(service=f"extra-{i}", workspace=f"workspace-{i}", attributes=[])
        props = scim_properties(directories)
        for target in directories:
            with self.subTest(target=target):
                full = props[f"otherJob.provisioner_full_{target}.quartzCron"]
                step = props[f"changeLog.consumer.provisioner_incremental_{target}.quartzCron"]
                self.assertRegex(full, r"^\d+ 0/5 \* \* \* \?$")
                self.assertRegex(step, r"^\d+/15 \* \* \* \* \?$")
                second = int(full.split()[0])
                offset = int(step.split("/")[0])
                self.assertIn(second, range(60))
                self.assertIn(second % 15, range(4, 12))
                self.assertIn(offset, range(15))
                self.assertNotEqual(second % 15, offset)

    def test_scim_profile_fields_follow_each_component(self):
        del self.connections["figma"]["spec"]["attributes"]
        directories = permissions.render(self.compile())["directories"]
        self.assertEqual(directories["figmaDirectory"]["attributes"], [])
        department = "/urn:ietf:params:scim:schemas:extension:enterprise:2.0:User/department"
        self.assertIn(dict(name="department", path=department, label="부서"),
                      directories["slackDirectory"]["attributes"])

        required = [dict(name="userName"), dict(name="externalId"), dict(name="active", type="boolean")]
        common = [*required, dict(name="displayName"), dict(name="email", path="/emails/0/value")]
        expected = {
            "figmaDirectory": required,
            "awsIamIdC": common,
            "chatgptDirectory": common,
            "slackDirectory": [*common, dict(name="title"), dict(name="department", path=department)],
        }
        self.assertEqual(directories.keys(), expected.keys())
        props = scim_properties(directories)
        for target, fields in expected.items():
            prefix = f"provisioner.{target}."
            self.assertEqual(json.loads(props[prefix + "nativeAttributesEntities"]), fields)
            self.assertEqual(props[prefix + "loadEntitiesToGenericGrouperTable"], "true")
            self.assertEqual(props[prefix + "entityAttributeValueCache0entityAttribute"], "id")
            self.assertEqual(props[prefix + "deleteEntities"], "false")
        # The Slack-only CRUD override must follow externalId if the template is reordered.
        slack = "provisioner.slackDirectory.targetEntityAttribute."
        link = next(key.removesuffix(".name") for key, value in props.items()
                    if key.startswith(slack) and key.endswith(".name") and value == "externalId")
        self.assertEqual(props[link + ".update"], "false")
        self.assertNotEqual(props.get(link + ".insert"), "false")

    def test_another_scim_service_uses_its_own_directory_and_reviewers(self):
        self.app["spec"].update(type="saas", scim={"provisioner": "forecastDirectory"})
        permission = dict(id="Read", title="실적 조회", description="분기별 실적을 봅니다.",
                          request=dict(approvers=["hana.lee"]))
        data = self.compile(self.app, policy("forecast-read", "test-forecast", permissions=[permission]))
        grant = data["requests"]["access:test-forecast:Read"]
        self.assertEqual(grant["targets"], ["forecastDirectory"])
        self.assertEqual(grant["approvers"], ["hana.lee"])
        self.assertNotIn("seats", next(p for p in data["products"] if p["id"] == "test-forecast"))
        self.assertEqual(data["directories"]["chatgptDirectory"]["service"], "chatgpt")
        self.assertEqual(data["directories"]["forecastDirectory"]["service"], "test-forecast")
        props = scim_properties(data["directories"])
        self.assertEqual(props["provisioner.forecastDirectory.selectMemberships"], "true")

    def test_group_budget_service_can_also_offer_permissions(self):
        self.app["spec"].update(type="saas", scim={"provisioner": "forecastDirectory"})
        view = dict(code="View", label="실적 보기", description="월별 매출 실적을 조회합니다.", budget=5)
        seats = dict(fulfillment="groupBudget", request=dict(approvers=["maya.patel"]), options=[view])
        rule = policy("forecast-seats", "test-forecast", seats=seats)
        first = permissions.render(self.compile(self.app, rule))
        products = {item["id"]: item for item in first["products"]}
        self.assertEqual(products["chatgpt"]["fulfillment"], "groupBudget")
        self.assertEqual(products["figma"]["fulfillment"], "manual")
        self.assertNotIn("fulfillment", products["aws"])
        forecast = products["test-forecast"]
        self.assertEqual(forecast["group"], "app:test-forecast:users")
        self.assertEqual(forecast["fulfillment"], "groupBudget")
        self.assertEqual(forecast["approvers"], ["maya.patel"])
        self.assertEqual(forecast["seats"], {"View": dict(label=view["label"], description=view["description"],
                                                         budget=5)})
        seats["options"].append(dict(code="Planner2", label="매출 예측", description="예상 실적을 작성합니다.", budget=35))
        permission = dict(id="Export", title="실적 내보내기", description="실적을 파일로 내려받습니다.",
                          request=dict(approvers=["hana.lee"]))
        extra = policy("forecast-export", "test-forecast", permissions=[permission])
        data = self.compile(self.app, rule, extra)
        product = next(item for item in data["products"] if item["id"] == "test-forecast")
        self.assertEqual(product["seats"].keys(), {"View", "Planner2"})
        grant = data["requests"]["access:test-forecast:Export"]
        self.assertEqual(grant["targets"], ["forecastDirectory"])
        self.assertEqual(grant["approvers"], ["hana.lee"])
        directories = data["directories"]
        workspace = "047b7480-a321-5ead-8472-f2d61c024491"
        self.assertEqual(directories["forecastDirectory"]["workspace"], workspace)
        self.assertNotRegex(json.dumps(permissions.backstage(data)),
                            r"fulfillment|forecastDirectory|Planner2|" + workspace)
        props = scim_properties(directories)
        self.assertEqual(props["provisioner.forecastDirectory.scimType"], "generic")
        self.assertEqual(props["provisioner.forecastDirectory.bearerTokenExternalSystemConfigId"], "test_forecast")
        self.assertEqual(props["grouper.wsBearerToken.test_forecast.endpoint"],
                         f"https://scim.poc.localhost:8443/ws/{workspace}/scim/v2")
        self.assertEqual(props["grouper.wsBearerToken.test_forecast.accessTokenPassword.elConfig"],
                         "${elUtils.readFileIntoStringUtf8('/run/secrets/scim-test-forecast-token')}")
        full = props["otherJob.provisioner_full_forecastDirectory.quartzCron"]
        step = props["changeLog.consumer.provisioner_incremental_forecastDirectory.quartzCron"]
        self.assertEqual(full, "4 0/5 * * * ?")
        self.assertEqual(step, "1/15 * * * * ?")

    def test_scim_rejects_collisions_before_registration(self):
        scim = {"provisioner": "forecastDirectory"}
        self.app["spec"].update(type="saas", scim=scim)
        existing = self.compile()["directories"]["chatgptDirectory"]
        for field, value in (("workspace", existing["workspace"]), ("directory", "chatgpt enterprise"),
                             ("provisioner", "CHATGPTDIRECTORY"), ("provisioner", "MembershipBudget")):
            with self.subTest(field=field), patch.dict(scim, {field: value}), self.assertRaises(ValueError):
                self.compile(self.app)
        other, _ = application("planning")
        other["spec"].update(title="연간 계획", type="saas", scim=dict(provisioner="planningDirectory",
                                workspace="047b7480-a321-5ead-8472-f2d61c024491"))
        for pair in ((other, self.app), (self.app, other)):
            with self.assertRaisesRegex(ValueError, "duplicate SCIM workspace"):
                self.compile(*pair)

    def test_scim_directory_name_fits_the_workspace_with_or_without_an_override(self):
        spec = self.app["spec"]
        spec.update(title="가" * 256, type="saas", scim={"provisioner": "forecastDirectory"})
        with self.assertRaisesRegex(ValueError, "255"):
            self.compile(self.app)
        spec["scim"]["directory"] = "가" * 255
        self.assertEqual(self.compile(self.app)["directories"]["forecastDirectory"]["directory"], "가" * 255)

    def test_seat_service_cannot_reuse_an_application_or_approval_group_name(self):
        seats = self.spec("chatgpt", "seats")["seats"]
        for service in ("approvers", "testforecast"):
            component, _ = application(service)
            component["spec"].update(type="saas", scim=dict(provisioner="forecastDirectory"))
            with self.subTest(service=service), self.assertRaises(ValueError):
                self.compile(self.app, self.rule, component, policy("seats", service, seats=seats))

    def test_group_budget_requires_scim_and_valid_options(self):
        option = dict(code="Planner", label="매출 예측", description="월별 매출을 예측합니다.", budget=35)
        seats = dict(fulfillment="groupBudget", request=dict(approvers=["bob"]), options=[option])
        rule = policy("forecast-seats", "test-forecast", seats=seats)
        with self.assertRaisesRegex(ValueError, "SCIM"):
            self.compile(self.app, rule)
        self.app["spec"].update(type="saas", scim={"provisioner": "forecastDirectory"})
        with patch.dict(seats), self.assertRaisesRegex(ValueError, "fulfillment"):
            del seats["fulfillment"]
            self.compile(self.app, rule)
        for key, invalid in (("fulfillment", ["other", None]), ("options", [[], {}, [option, option]])):
            for value in invalid:
                with self.subTest(field=key, value=value), patch.dict(seats, {key: value}), self.assertRaises(ValueError):
                    self.compile(self.app, rule)
        for code in ("Return", "REVIEW", "rEtUrN", "review", "1seat", "bad-id", "a" * 33, "", None):
            with self.subTest(code=code), patch.dict(option, code=code), self.assertRaisesRegex(ValueError, "seat code"):
                self.compile(self.app, rule)

    def test_builtin_products_keep_their_required_policies(self):
        for target, field in (("chatgpt", "seats"), ("figma", "seats"), ("figma", "permissions"),
                              ("aws", "permissions"), ("slack", "accountProvisioningGroup")):
            others = [p for p in self.policies.values()
                      if p["spec"]["targetRef"]["name"] != target or field not in p["spec"]]
            with self.subTest(target=target, field=field), self.assertRaises(ValueError):
                permissions.catalog([*self.systems.values(), *self.connections.values(), *others])

    def test_scim_provider_profile_is_independent_of_connector_id(self):
        figma, slack = (self.connections[name]["spec"] for name in ("figma", "slack"))
        with patch.dict(figma, provisioner=slack["provisioner"]), self.assertRaisesRegex(ValueError, "duplicate provisioner"):
            self.compile()
        with patch.dict(slack, provisioner="renamedConnector"):
            props = scim_properties(self.compile()["directories"])
        self.assertEqual(props["provisioner.renamedConnector.targetEntityAttribute.3.update"], "false")
        del self.connections["figma"]
        with self.assertRaises(ValueError):
            self.compile()

    def test_custom_scim_schedule_follows_configuration(self):
        schedule = {"fullSecond": 34, "incrementalOffset": 2}
        self.app["spec"].update(type="saas", scim={"provisioner": "forecastDirectory", "syncSchedule": schedule})
        props = scim_properties(self.compile(self.app)["directories"])
        self.assertEqual(props["otherJob.provisioner_full_forecastDirectory.quartzCron"], "34 0/5 * * * ?")
        self.assertEqual(props["changeLog.consumer.provisioner_incremental_forecastDirectory.quartzCron"], "2/15 * * * * ?")
        for full, incremental in ((0, 2), (15, 2), (34, 4), (34, 15), (34, True), (64, 2)):
            with self.subTest(full=full, incremental=incremental), patch.dict(
                schedule, fullSecond=full, incrementalOffset=incremental
            ), self.assertRaisesRegex(ValueError, "syncSchedule"):
                self.compile(self.app)

    def test_scim_connection_ref_selects_the_endpoint_and_bearer_secret(self):
        component = self.app["spec"]
        component.update(type="saas")
        connection = dict(
            apiVersion=API, kind="ScimConnection", metadata=dict(name="forecast-connection", namespace="portal"),
            spec=dict(targetRef={"group": "portal.syscall.io", "kind": "Component", "name": "test-forecast"},
                      baseUrl="https://scim.example.org/v2/",
                      provisioner="forecastDirectory",
                      authentication={"type": "BearerToken", "secretRef": {"name": "scim-forecast"}},
                      syncSchedule={"full": {"interval": "P1D", "offset": "PT1H2M8S"},
                                    "incremental": {"interval": "PT20S", "offset": "PT3S"}}),
        )
        data = self.compile(self.app, connection)
        directory = data["directories"]["forecastDirectory"]
        self.assertEqual(directory["secretRef"], {"name": "scim-forecast", "key": "token"})
        self.assertFalse(directory["usesSandbox"])
        props = scim_properties(data["directories"])
        self.assertEqual(props["grouper.wsBearerToken.test_forecast.endpoint"], "https://scim.example.org/v2")
        self.assertEqual(props["otherJob.provisioner_full_forecastDirectory.quartzCron"], "8 2 1 * * ?")
        self.assertEqual(props["changeLog.consumer.provisioner_incremental_forecastDirectory.quartzCron"], "3/20 * * * * ?")
        routes = sync_access.tool_routes.render({}, {"forecastDirectory": directory}, CONFIG)
        self.assertEqual(len(routes[0]["spec"]["rules"]), 1)
        with self.assertRaisesRegex(ValueError, "existing Component"):
            self.compile(connection)
        duplicate = dict(connection, metadata=dict(name="another-connection", namespace="portal"))
        with self.assertRaisesRegex(ValueError, "already has a SCIM connection"):
            self.compile(self.app, connection, duplicate)
        for url in ("http://scim.example.org/v2", "https://a@scim.example.org/v2",
                    "https://scim.example.org/v2?token=example", "https://scim.poc.localhost:8443/v2"):
            with self.subTest(url=url), patch.dict(connection["spec"], baseUrl=url), self.assertRaisesRegex(ValueError, "baseUrl"):
                self.compile(self.app, connection)

    def test_new_service_can_use_manual_seats(self):
        name = self.app["metadata"]["name"]
        self.app["spec"].update(type="saas", scim={"provisioner": "forecastDirectory"})
        seats = dict(fulfillment="manual", request=dict(approvers=["bob"]), options=[
            dict(code="Planner", label="예측 담당자", description="월별 예측을 작성합니다.", budget=20)])
        rule = policy("forecast-seats", name, seats=seats)
        data = self.compile(self.app, rule)
        self.assertEqual(next(p for p in data["products"] if p["id"] == name)["fulfillment"], "manual")

    def test_backstage_publishes_only_public_fields(self):
        self.app["metadata"]["annotations"].update({
            "github.com/project-slug": "org/repo", "private/reviewers": "private-note",
        })
        self.app["metadata"]["managedFields"] = [{"manager": "private-note"}]
        self.rule["spec"]["application"]["request"]["approvers"] = ["internal.reviewer"]
        data = self.compile(self.app, self.rule)
        public = permissions.backstage(data)
        self.assertCountEqual([item["metadata"]["name"] for item in public], data["systems"].keys())
        for item in public:
            self.assertEqual(item["kind"], "Component")
            self.assertLessEqual(item["spec"].keys(), {"type", "owner", "lifecycle", "providesApis"})
            self.assertLessEqual(item["metadata"].keys(), {"name", "title", "description", "annotations", "links"})
        annotations = next(item["metadata"]["annotations"] for item in public
                           if item["metadata"]["name"] == "test-forecast")
        self.assertEqual(annotations["github.com/project-slug"], "org/repo")
        self.assertEqual(annotations["portal.syscall.io/component"], "portal/test-forecast")
        self.assertNotRegex(json.dumps(public), r"private-note|internal[.]reviewer|AccessPolicy")

    def test_reject_duplicate_resources_and_permissions(self):
        rows = self.spec("aws", "permissions")["permissions"]
        for extra in ((self.app,), (self.rule,), application("another-forecast"),
                      (policy("repeat-seats", "figma", seats=self.spec("figma", "seats")["seats"]),)):
            with self.assertRaises(ValueError):
                self.compile(self.app, self.rule, *extra)
        for key in (rows[0]["id"], rows[0]["id"].swapcase()):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.compile(policy("duplicate", "aws", permissions=[dict(rows[0], id=key)]))

    def test_policy_names_are_dns_subdomains_independent_of_the_application_host(self):
        for name in ("x", "1", "finance.reports", "finance." + "a" * 60):
            with self.subTest(name=name), patch.dict(self.rule["metadata"], name=name):
                self.assertIn("TestForecast", self.compile(self.app, self.rule)["applications"])
        for name in ("a..b", "Finance", "reports-", "z" * 254):
            with self.subTest(name=name), patch.dict(self.rule["metadata"], name=name), self.assertRaises(ValueError):
                self.compile(self.app, self.rule)

    def test_reject_invalid_references_and_connectors(self):
        ref = self.rule["spec"]["targetRef"]
        with patch.dict(self.rule["spec"]), self.assertRaises(ValueError):
            del self.rule["spec"]["targetRef"]
            self.compile(self.app, self.rule)
        for change in ({"name": "missing-service"}, {"name": []}, {"group": "other.io"}, {"kind": "AccessPolicy"},
                       {"namespace": "foreign"}):
            with self.subTest(change=change), patch.dict(ref, change), self.assertRaises(ValueError):
                self.compile(self.app, self.rule)
        for client in ("backstage", "account-console", "sso"):
            with self.subTest(client=client), self.assertRaises(ValueError):
                self.compile(*application(client))
        rules = self.spec("aws", "permissions")["permissions"]
        for fields in ({}, {"permissions": rules}, {"application": self.rule["spec"]["application"],
                                                    "licenseOperators": ["bob"]}):
            with self.subTest(fields=list(fields)), self.assertRaises(ValueError):
                self.compile(self.app, policy("invalid", "test-forecast", **fields))

    def test_reject_invalid_access_settings(self):
        app = self.rule["spec"]["application"]
        aws = self.spec("aws", "permissions")
        permission = aws["permissions"][0]
        seats = self.spec("figma", "seats")["seats"]
        view = next(row for row in seats["options"] if row["code"] == "View")
        enterprise = self.spec("chatgpt", "seats")["seats"]["options"][0]
        scim = self.connections["figma"]["spec"]
        attribute = dict(name="displayName", label="표시 이름")
        scim["attributes"] = [attribute]
        for obj, field, invalid in (
            (scim, "targetRef", [{}, None]),
            (scim, "provisioner", ["awsIamIdC", "membershipBudget", "bad-id", None]),
            (scim, "baseUrl", ["", None, 42, "not-a-url", "https://scim.poc.localhost:8443/ws/invalid/scim/v2"]),
            (scim, "directory", [" ", "<html>", "가" * 256]),
            (scim, "attributes", [{}, [{"name": "title"}], [attribute, dict(attribute, name="DISPLAYNAME")],
                                  [dict(name="active", label="계정 활성", path="/displayName")]]),
            (attribute, "name", ["id", "USERname", "externalId", "password", "active", "Active", "bad-id"]),
            (attribute, "path", ["/ID", "/userName", "/externalId", "/active", "/ACTIVE", "/Password/value",
                                 "emails/0", "/emails//value"]),
            (self.app["spec"], "keywords", ["AWS IAM", [" "], ["A", "A"], ["A", 3], [None]]),
            (self.app["spec"], "placeholder", ["<html>", None, [], " "]),
            (self.app["spec"], "icon", ["", "unavailable icon", 5, "a" * 501]),
            (self.app["spec"], "owner", ["team_name-", "team..two", "한글", "a" * 64]),
            (self.rule["spec"], "targetRef", [None, []]),
            (self.app["metadata"], "namespace", ["foreign"]),
            (self.rule["metadata"], "namespace", ["foreign"]),
            (app, "name", ["aws", "org", "DirectoryLoader", "aws:Development", None]),
            (app["request"], "approvers", [[], ["bob", "bob"], ["invalid@example.org"]]),
            (aws, "permissions", [[]]),
            (permission, "id", ["Seats", "Ops:Read", "bad-id", "A" * 49, 17]),
            (permission, "targets", [["chatgptDirectory"]]),
            (permission["request"], "approvers", [[], "bob"]),
            (permission["request"], "eligible", ["access:org:Employee", "app:license:operators",
                                                  "access:org:team-" + "a" * 49]),
            (self.spec("slack", "accountProvisioningGroup"), "accountProvisioningGroup", ["access:org:Grouper-Admin"]),
            (self.spec("grouper", "licenseOperators"), "licenseOperators", [[], ["not valid"]]),
            (seats["request"], "approvers", [[], ["bob", "bob"]]),
            (seats, "options", [[*seats["options"], view], []]),
            (view, "code", ["Enterprise"]),
            (view, "budget", [1]),
            (enterprise, "code", ["Planner"]),
            (enterprise, "budget", [-1, True, 1.5, 21474837]),
        ):
            for value in invalid:
                with self.subTest(field=field, value=value), patch.dict(obj, {field: value}):
                    with self.assertRaises(ValueError):
                        self.compile(self.app, self.rule)

    def test_invalid_source_or_duplicate_yaml_keys_stop_before_kubectl(self):
        with patch.object(sync_access, "subprocess") as commands:
            with self.assertRaises(ValueError):
                sync_access.read_components("unknown")
            valid = (CONFIG / "components.yaml").read_bytes()
            invalid = b"spec:\n  title: A\n  title: B\n"
            for documents in ([invalid], [valid, invalid]):
                with patch.object(Path, "read_bytes", side_effect=documents):
                    with self.assertRaisesRegex(ValueError, "Duplicate"):
                        sync_access.read_components("file")
            self.assertFalse(commands.mock_calls)

    def test_file_reads_back_catalog_kinds_in_order_and_cluster_uses_all(self):
        self.systems["aws"]["spec"]["title"] = "서버에서 반환한 명칭"
        self.spec("grouper", "licenseOperators")["licenseOperators"] = ["hana.lee"]
        server = [self.rule, *reversed(self.policies.values()), self.app, *reversed(self.systems.values()),
                  *reversed(self.connections.values())]
        self.enterContext(patch.object(sync_access.roster, "validate_catalog"))
        with patch.object(sync_access, "CONFIG", CONFIG), patch.object(sync_access, "subprocess") as commands:
            commands.check_output.return_value = json.dumps({"items": server})
            applied = sync_access.read_components("file")
            self.assertEqual(list(applied["systems"]), list(self.systems))
            self.assertEqual(list(applied["policies"]), list(self.policies))
            self.assertEqual(list(applied["connections"]), list(self.connections))
            self.assertEqual(applied["systems"]["aws"]["spec"]["title"], self.systems["aws"]["spec"]["title"])
            self.assertEqual(applied["licenseOperators"], ["hana.lee"])
            self.assertIn("TestForecast", sync_access.read_components("cluster")["applications"])
            commands.run.assert_called_once()
            for name in ("components.yaml", "permissions.yaml", "scim-connections.yaml"):
                self.assertIn(CONFIG / name, commands.run.call_args.args[0])
            self.assertEqual(commands.check_output.call_count, 2)
            for call in commands.check_output.call_args_list:
                for resource in ("components.portal.syscall.io", "accesspolicies.portal.syscall.io",
                                 "scimconnections.portal.syscall.io"):
                    self.assertIn(resource, " ".join(call.args[0]))


class PublishedAccess(unittest.TestCase):
    def setUp(self):
        state = Path(self.enterContext(TemporaryDirectory()))
        self.kube = state / "kube"
        self.kube.mkdir()
        self.candidate = self.kube / "candidate"
        self.enterContext(patch.multiple(sync_access, CONFIG=CONFIG, STATE=self.kube, GROUPER=TEMPLATES,
                                         KEYCLOAK=ROOT / "keycloak/mounts"))
        validate = partial(sync_access.roster.validate_catalog, source=ROOT / "ad/mounts", state=state)
        self.enterContext(patch.object(sync_access.roster, "validate_catalog", validate))
        self.env = self.enterContext(patch.dict(sync_access.os.environ, POC_GROUPER="true"))
        self.secrets = self.enterContext(patch.object(sync_access, "oidc_secret"))
        self.scim_token = self.enterContext(patch.object(sync_access.scim, "bearer_token"))
        self.validate_routes = self.enterContext(patch.object(sync_access.subprocess, "run"))
        self.read = self.enterContext(patch.object(sync_access, "read_components"))
        self.catalog = permissions.load(CONFIG / "permissions.yaml")
        self.read.return_value = self.catalog
        sync_access.sync()
        self.deployed = self.files(self.kube)

    def files(self, root):
        return {name: (root / name).read_bytes() for name in sync_access.OUTPUTS}

    def move_vpn(self):
        # Preserve the existing Grouper form and AD group, but give it a different client and host.
        resources = [item for name, item in self.catalog["systems"].items() if name != "vpn"]
        resources += [item for item in self.catalog["policies"].values() if item["spec"]["targetRef"]["name"] != "vpn"]
        resources.extend(self.catalog["connections"].values())
        component, rule = application("office-vpn")
        rule["spec"]["application"]["name"] = "VPN"
        self.read.return_value = permissions.catalog([*resources, component, rule])

    def test_rejected_routes_never_replace_the_deployed_catalog(self):
        self.assertIn("--dry-run=server", self.validate_routes.call_args.args[0])
        self.assertEqual(self.validate_routes.call_args.kwargs["input"], self.deployed["tools.yaml"])
        self.move_vpn()
        self.validate_routes.side_effect = sync_access.subprocess.CalledProcessError(1, "kubectl")
        with self.assertRaises(sync_access.subprocess.CalledProcessError):
            sync_access.sync()
        self.assertIn(b"office-vpn", self.validate_routes.call_args.kwargs["input"])
        self.assertFalse(self.candidate.exists())
        self.assertEqual(self.files(self.kube), self.deployed)

    def test_missing_scim_secret_never_replaces_the_deployed_catalog(self):
        self.scim_token.side_effect = ValueError("missing SCIM bearer credential")
        with self.assertRaisesRegex(ValueError, "missing SCIM bearer credential"):
            sync_access.sync()
        self.assertFalse(self.candidate.exists())
        self.assertEqual(self.files(self.kube), self.deployed)

    def test_unsuccessful_seed_then_core_restart_keeps_the_original_deployment(self):
        self.move_vpn()
        sync_access.sync()
        self.assertTrue(self.candidate.is_dir())
        self.assertEqual(self.files(self.kube), self.deployed)
        # A refused seed never calls --promote. Core must not retry it or switch clients.
        self.env["POC_GROUPER"] = "false"
        self.read.reset_mock()
        self.secrets.reset_mock()
        sync_access.sync()
        self.read.assert_not_called()
        self.assertIn("vpn", {call.args[0] for call in self.secrets.call_args_list})
        self.assertFalse(self.candidate.exists())
        self.assertEqual(self.files(self.kube), self.deployed)

    def test_sso_refreshes_approved_clients_without_promoting_candidate(self):
        self.move_vpn()
        sync_access.sync()
        self.assertTrue(self.candidate.is_dir())
        path = self.kube / "applications.yaml"
        stale = yaml.safe_load(path.read_bytes())
        rabbitmq = next(c for c in stale["clients"] if c["clientId"] == "rabbitmq")
        rabbitmq["attributes"]["access.token.lifespan"] = "60"
        path.write_text(yaml.safe_dump(stale), encoding="utf-8")

        self.env["POC_GROUPER"] = "false"
        self.read.reset_mock()
        self.secrets.reset_mock()
        sync_access.sync()

        self.read.assert_not_called()
        self.assertNotIn("office-vpn", {call.args[0] for call in self.secrets.call_args_list})
        self.assertFalse(self.candidate.exists())
        self.assertEqual(self.files(self.kube), self.deployed)

    def test_promote_uses_only_the_checked_files_and_unchanged_restarts_skip_staging(self):
        sync_access.sync()
        self.assertFalse(self.candidate.exists())
        self.move_vpn()
        sync_access.sync()
        checked = self.files(self.candidate)
        for name in ("applications.yaml", "tools.yaml", "components.yaml", "permissions.json"):
            self.assertIn(b"office-vpn", checked[name])
        self.read.reset_mock()
        sync_access.promote()
        sync_access.promote()
        self.read.assert_not_called()
        self.assertEqual(self.files(self.kube), checked)
        self.assertFalse(self.candidate.exists())
        sync_access.sync()
        self.assertFalse(self.candidate.exists())

    def test_contractors_cannot_take_over_an_approval_group(self):
        self.catalog["requests"]["access:VPN"]["approvers"] = ["seojin.yun"]
        with self.assertRaisesRegex(ValueError, "seojin.yun"):
            sync_access.sync()
        self.assertEqual(self.files(self.kube), self.deployed)
        self.assertFalse(self.candidate.exists())

    def test_new_hire_can_replace_a_reviewer_going_on_leave_in_the_same_deployment(self):
        people = sync_access.roster.read_people(ROOT / "ad/mounts")
        people["new.hire"] = dict(people["sofia.chen"], login="new.hire", employee_id="E0998")
        people["sofia.chen"]["status"] = "leave"
        for employee in people.values():
            if employee["manager"] == "sofia.chen":
                employee["manager"] = "new.hire"
        key = "access:aws:Operations"
        with patch.object(sync_access.roster, "read_people", return_value=people):
            with self.assertRaisesRegex(ValueError, "sofia.chen"):
                sync_access.sync()
            self.catalog["requests"][key]["approvers"] = ["new.hire"]
            sync_access.sync()
            self.assertEqual(self.files(self.kube), self.deployed)
            staged = json.loads((self.candidate / "permissions.json").read_bytes())
            self.assertEqual(staged["requests"][key]["approvers"], ["new.hire"])

    def test_incomplete_candidate_cannot_partially_replace_the_gateway(self):
        self.candidate.mkdir()
        (self.candidate / "applications.yaml").write_text("realm: world\nclients: []\n")
        with self.assertRaises(FileNotFoundError):
            sync_access.promote()
        self.assertEqual(self.files(self.kube), self.deployed)
