"""Keep component and policy manifests compatible with Kubernetes pruning and server-side apply."""
from pathlib import Path
import unittest

import yaml

from bootstrap import permissions

CONFIG = Path(__file__).resolve().parents[1] / "portal/config"


class PortalCRDs(unittest.TestCase):
    def catalog(self, plural, filename):
        crd = yaml.safe_load((CONFIG / f"crds/{plural}.yaml").read_bytes())
        definition = crd["spec"]
        (version,) = [v for v in definition["versions"] if v["storage"]]
        self.assertEqual(crd["metadata"]["name"], plural + "." + definition["group"])
        self.assertEqual(definition["scope"], "Namespaced")
        self.assertTrue(version["served"])
        api = definition["group"] + "/" + version["name"]
        schema = version["schema"]["openAPIV3Schema"]["properties"]["spec"]
        entries = {}
        for obj in yaml.safe_load_all((CONFIG / filename).read_bytes()):
            name = obj["metadata"]["name"]
            with self.subTest(kind=obj["kind"], name=name):
                self.assertNotIn(name, entries)
                entries[name] = obj["spec"]
                self.assertEqual(obj["apiVersion"], api)
                self.assertEqual(obj["kind"], definition["names"]["kind"])
                self.assertEqual(obj["metadata"]["namespace"], "portal")
                self.check_fields(obj["spec"], schema)
        self.assertTrue(entries)
        return entries, schema

    def test_catalog_fields_and_policy_targets(self):
        components, component = self.catalog("components", "components.yaml")
        policies, policy = self.catalog("accesspolicies", "permissions.yaml")
        connections, connection = self.catalog("scimconnections", "scim-connections.yaml")
        self.assertLessEqual({spec["targetRef"]["name"] for spec in connections.values()}, set(components))
        self.assertCountEqual(connection["required"], ["targetRef", "baseUrl", "authentication", "provisioner"])
        self.assertNotIn("access", component["properties"])
        keywords = component["properties"]["keywords"]
        self.assertEqual(keywords["type"], "array")
        self.assertEqual(keywords["x-kubernetes-list-type"], "set")
        self.assertEqual(keywords["items"]["type"], "string")
        self.assertIn("IAM Identity Center", components["aws"]["keywords"])
        self.assertEqual(component["properties"]["placeholder"]["type"], "string")
        self.assertNotIn("scim", component["required"])
        scim = component["properties"]["scim"]
        self.assertEqual(scim["required"], ["provisioner"])
        workspace = scim["properties"]["workspace"]
        self.assertEqual(scim["properties"]["directory"]["maxLength"], 255)
        self.assertIn({"properties": {"title": {"maxLength": 255}}}, component["anyOf"])
        self.assertIn({"properties": {"scim": {"required": ["directory"]}}}, component["anyOf"])
        self.check_fields({"provisioner": "forecastDirectory"}, scim)
        self.check_fields("047b7480-a321-5ead-8472-f2d61c024491", workspace)
        for invalid in ("047B7480-A321-5EAD-8472-F2D61C024491", "047b7480a3215ead8472f2d61c024491", "forecast"):
            self.assertNotRegex(invalid, workspace["pattern"])
        attributes = scim["properties"]["attributes"]
        self.assertEqual(attributes["x-kubernetes-list-type"], "map")
        self.assertEqual(attributes["x-kubernetes-list-map-keys"], ["name"])
        self.assertCountEqual(attributes["items"]["required"], ["name", "label"])
        variants = {"permissions", "seats", "application", "accountProvisioningGroup", "licenseOperators"}
        self.assertCountEqual(policy["oneOf"], [{"required": [key]} for key in variants])
        for name, spec in policies.items():
            with self.subTest(policy=name):
                self.assertEqual(len(variants.intersection(spec)), 1)
                target = spec["targetRef"]
                self.assertEqual(target["group"], "portal.syscall.io")
                self.assertEqual(target["kind"], "Component")
                self.assertIn(target["name"], components)

    def check_fields(self, value, schema):
        if isinstance(value, dict):
            self.assertEqual(schema["type"], "object")
            self.assertLessEqual(set(schema.get("required", [])), value.keys())
            self.assertLessEqual(value.keys(), schema["properties"].keys())
            for key, child in value.items():
                self.check_fields(child, schema["properties"][key])
        elif isinstance(value, list):
            self.assertEqual(schema["type"], "array")
            self.assertGreaterEqual(len(value), schema.get("minItems", 0))
            for item in value:
                self.check_fields(item, schema["items"])
        else:
            self.assertIs(type(value), {"string": str, "integer": int, "boolean": bool}[schema["type"]])
            if "enum" in schema:
                self.assertIn(value, schema["enum"])
            if isinstance(value, str):
                self.assertGreaterEqual(len(value), schema.get("minLength", 0))
                self.assertLessEqual(len(value), schema.get("maxLength", len(value)))
            if "pattern" in schema:
                # Python's Unicode \w corresponds to these Go RE2 character classes.
                self.assertRegex(value, schema["pattern"].replace(r"\p{L}\p{N}_", r"\w"))
            if "pattern" in schema.get("not", {}):
                self.assertNotRegex(value, schema["not"]["pattern"])

    def test_seat_fulfillment_and_codes(self):
        _, schema = self.catalog("accesspolicies", "permissions.yaml")
        seats = schema["properties"]["seats"]
        self.assertIn("fulfillment", seats["required"])
        fields = seats["properties"]
        self.assertCountEqual(fields["fulfillment"]["enum"], ["groupBudget", "manual"])
        code = fields["options"]["items"]["properties"]["code"]
        self.assertEqual(code["maxLength"], 32)
        for value in ("View", "Planner2", "a" * 32):
            self.check_fields(value, code)
            self.assertNotRegex(value, code["not"]["pattern"])
        for value in ("1seat", "bad-id", "a" * 33):
            self.assertNotRegex(value, code["pattern"])
        for value in ("Return", "REVIEW", "rEtUrN", "review"):
            self.assertRegex(value, code["not"]["pattern"])

    def test_hr_groups_and_ad_logins_match_the_catalog(self):
        _, policy = self.catalog("accesspolicies", "permissions.yaml")
        fields = policy["properties"]
        request = fields["application"]["properties"]["request"]["properties"]
        for key in (fields["accountProvisioningGroup"], request["eligible"]):
            self.assertIn(r"\p{L}\p{N}", key["pattern"])
            self.check_fields("access:org:team-데이터_2", key)
        rules = {"approvers": ["minji.kim"], "eligible": "access:org:team-데이터_2"}
        item = fields["licenseOperators"]["items"]
        self.assertEqual((item["minLength"], item["maxLength"]), (3, 20))
        for login in ("minji.kim", "a-9", "a" * 20):
            self.check_fields(login, item)
            permissions.request_rules(dict(rules, approvers=[login]), "sample")
        for login in ("ab", "minji.", "new.hire-", "new..hire", "a" * 21):
            with self.subTest(login=login):
                if ".." in login:
                    self.assertRegex(login, item["not"]["pattern"])
                else:
                    self.assertNotRegex(login, item["pattern"])
                with self.assertRaises(ValueError):
                    permissions.request_rules(dict(rules, approvers=[login]), "sample")

    def test_list_identity_for_server_side_apply(self):
        _, schema = self.catalog("accesspolicies", "permissions.yaml")
        fields = schema["properties"]
        seats = fields["seats"]["properties"]
        for entries, key in ((seats["options"], "code"), (fields["permissions"], "id")):
            self.assertEqual(entries["x-kubernetes-list-type"], "map")
            self.assertEqual(entries["x-kubernetes-list-map-keys"], [key])
            self.assertIn(key, entries["items"]["required"])
        logins = fields["licenseOperators"]
        self.assertEqual(logins["x-kubernetes-list-type"], "set")
        self.assertEqual(logins["items"]["type"], "string")
        for resource in (seats, fields["permissions"]["items"]["properties"], fields["application"]["properties"]):
            request = resource["request"]
            self.assertIn("approvers", request["required"])
            self.assertEqual(request["properties"]["approvers"], logins)
            self.assertEqual("eligible" in request["properties"], resource is not seats)
