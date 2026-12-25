"""Test HR validation, publication and directory retries with a local LDAP double."""
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from ldap3 import Connection, MOCK_SYNC, MODIFY_ADD, MODIFY_REPLACE, NONE, Server
import yaml

from bootstrap import directory, permissions, roster


ROOT = Path(__file__).resolve().parents[1]


class RosterFixture(unittest.TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(TemporaryDirectory()))
        self.source = self.state / "ad"
        self.source.mkdir()
        self.kube = self.state / "kube"
        self.kube.mkdir()
        self.credentials = self.state / "credentials"
        self.credentials.mkdir()
        (self.credentials / "demo-password").write_text("example-demo")
        (self.credentials / "keycloak-ldap").write_text("example-service")
        self.catalog = dict(requests={"access:VPN": dict(approvers=["bob"], directoryGroup="Portal-VPN")},
                            products=[dict(id="figma", seats={}, approvers=["bob"])], licenseOperators=["bob"])
        (self.kube / "permissions.json").write_text(json.dumps(self.catalog))
        self.rows = {}
        for name in ("staff", "contractors"):
            with (ROOT / "ad/mounts" / f"{name}.psv").open(encoding="utf-8") as data:
                self.rows[name] = {row["login"]: row for row in csv.DictReader(data, delimiter="|")
                                   if row["login"] in {"alice", "bob", "admin", "seojin.yun"}}
        self.staff = self.rows["staff"]
        self.staff["alice"]["manager"] = "bob"
        self.contractor = self.rows["contractors"]["seojin.yun"]
        self.contractor["manager"] = "bob"

    def prepare(self):
        for name, rows in self.rows.items():
            with (self.source / f"{name}.psv").open("w", newline="", encoding="utf-8") as data:
                writer = csv.DictWriter(data, fieldnames=next(iter(rows.values())).keys(), delimiter="|")
                writer.writeheader()
                writer.writerows(rows.values())
        roster.prepare(state=self.state, source=self.source)


class RosterTests(RosterFixture):
    def test_shipped_roster_and_policies_agree(self):
        catalog = permissions.load(ROOT / "portal/config/permissions.yaml")
        people = roster.validate_catalog(catalog, state=self.state, source=ROOT / "ad/mounts")
        self.assertEqual(len(people), 28)
        self.assertEqual(people["alice"]["manager"], "jae.park")

    def test_private_data_and_disabled_logins_do_not_reach_the_staff_catalog(self):
        self.staff["alice"]["display"] = "Alice: 서비스 | 운영 #1"
        self.staff["admin"]["status"] = "leave"
        self.contractor["status"] = "departed"
        self.prepare()
        data = (self.credentials / "backstage-people.yaml").read_text()
        group, alice, bob = yaml.safe_load_all(data)
        self.assertEqual(group["metadata"]["name"], "employees")
        self.assertEqual(alice["spec"]["profile"], dict(displayName="Alice: 서비스 | 운영 #1", email="alice@example.org"))
        self.assertEqual(bob["metadata"]["name"], "bob")
        self.assertNotIn(self.staff["alice"]["employee_id"], data)
        self.assertEqual(json.loads((self.kube / "employment.json").read_bytes()),
                         {"leave": ["admin"], "departed": ["seojin.yun"]})
        self.assertEqual((self.credentials / "demo-accounts").read_text().splitlines(),
                         ["alice@example.org example-demo", "bob@example.org example-demo"])

    def test_check_both_files_before_replacing_any_output(self):
        self.prepare()
        outputs = [self.kube / "roster.json", self.kube / "employment.json",
                   self.credentials / "demo-accounts", self.credentials / "backstage-people.yaml"]
        before = [path.read_bytes() for path in outputs]
        for field, value in (("login", "alice"), ("employee_id", self.staff["alice"]["employee_id"]),
                             ("manager", "unknown"), ("status", "disabled"), ("given", "")):
            with self.subTest(field=field), patch.dict(self.contractor, {field: value}):
                with self.assertRaises(ValueError):
                    self.prepare()
                self.assertEqual([path.read_bytes() for path in outputs], before)
        self.staff["bob"]["manager"] = "alice"
        with self.assertRaisesRegex(ValueError, "cycle"):
            self.prepare()
        self.staff["alice"]["status"] = "leave"
        with self.assertRaisesRegex(ValueError, "inactive manager"):
            self.prepare()

    def test_account_names_and_group_names_share_the_ad_namespace(self):
        with patch.dict(self.staff["alice"], department="engineering"), self.assertRaisesRegex(ValueError, "Conflicting"):
            self.prepare()
        with patch.dict(self.contractor, login="portal-vpn"), self.assertRaisesRegex(ValueError, "Conflicting"):
            self.prepare()

    def test_new_login_must_work_as_a_username_email_and_catalog_entity(self):
        for login in ("ab", "new.hire-", "new.hire.", "new..hire", "a" * 21):
            with self.subTest(login=login), patch.dict(self.staff["alice"], login=login):
                with self.assertRaisesRegex(ValueError, "invalid or reserved login"):
                    self.prepare()
        self.assertFalse((self.kube / "roster.json").exists())
        self.staff["alice"]["login"] = "a-9"
        self.contractor["login"] = "a" * 20
        self.prepare()
        published = json.loads((self.kube / "roster.json").read_bytes())
        self.assertIn("a-9", published)
        self.assertIn("a" * 20, published)

    def test_validate_all_reviewer_types_against_candidate_before_publishing(self):
        self.prepare()
        candidate = self.kube / "candidate"
        candidate.mkdir()
        self.staff["alice"]["status"] = "leave"
        for rules, field, login in [(self.catalog, "licenseOperators", "seojin.yun"),
                                    (self.catalog["products"][0], "approvers", "alice"),
                                    (self.catalog["requests"]["access:VPN"], "approvers", "absent")]:
            with self.subTest(login=login), patch.dict(rules, {field: [login]}):
                (candidate / "permissions.json").write_text(json.dumps(self.catalog))
                with self.assertRaisesRegex(ValueError, login):
                    self.prepare()
        self.catalog["requests"]["access:VPN"]["directoryGroup"] = "Portal-Candidate"
        (candidate / "permissions.json").write_text(json.dumps(self.catalog))
        self.prepare()
        self.assertEqual(json.loads((self.kube / "employment.json").read_bytes())["leave"], ["alice"])

    def test_keep_tombstones_and_reject_absent_or_reassigned_logins(self):
        self.prepare()
        alice = self.staff.pop("alice")
        with self.assertRaisesRegex(ValueError, "Missing roster row"):
            self.prepare()
        self.staff["alice"] = alice
        with patch.dict(alice, employee_id="E5678"), self.assertRaisesRegex(ValueError, "reassign"):
            self.prepare()
        alice["status"] = "departed"
        self.prepare()
        self.prepare()
        alice["status"] = "active"
        with self.assertRaisesRegex(ValueError, "departed login"):
            self.prepare()


class DirectoryLifecycleTests(RosterFixture):
    def setUp(self):
        super().setUp()
        self.db = Connection(Server("mock", get_info=NONE), client_strategy=MOCK_SYNC,
                             check_names=False, raise_exceptions=True)
        self.db.bind()
        self.addCleanup(self.db.unbind)
        self.builtin = "CN=Users," + directory.BASE
        for parent in (directory.GROUPS, directory.PEOPLE, directory.SERVICES, self.builtin):
            self.db.strategy.add_entry(parent, {"objectClass": "organizationalUnit"})
        add = self.db.add

        def add_with_guid(dn, object_class, attributes):
            return add(dn, object_class, {**attributes, "objectGUID": uuid4().bytes_le})

        self.enterContext(patch.object(self.db, "add", side_effect=add_with_guid))
        for name in ("Domain Admins", "Enterprise Admins"):
            self.db.add(f"CN={name},{self.builtin}", "group", {"sAMAccountName": name})
        self.alice = "CN=alice," + directory.PEOPLE

    def seed(self):
        credentials = dict(DOMAIN_ADMIN_PASSWORD="example-admin", GROUPER_LDAP_PASSWORD="example-grouper")
        directory.seed(self.db, credentials, source=self.source, state=self.state)

    def members(self, name, parent=directory.GROUPS):
        return directory.member_dns(directory.find(self.db, parent, name))

    def account(self, login="alice"):
        return directory.existing_accounts(self.db)[login]

    def test_preflight_reads_users_across_ad_pages(self):
        expected = {}
        for index in range(1001):
            login = f"user{index}"
            dn = f"CN={login},{directory.PEOPLE}"
            self.db.add(dn, "user", {"sAMAccountName": login, "userAccountControl": 512})
            expected[login] = dn
        with patch.object(self.db, "search", wraps=self.db.search) as search:
            accounts = directory.existing_accounts(self.db)
        self.assertGreater(search.call_count, 1)
        self.assertEqual({login: row["dn"] for login, row in accounts.items()}, expected)

    def test_leave_rehire_and_departure_keep_guid_and_unrelated_account_flags(self):
        self.prepare()
        self.seed()
        self.assertIn(self.alice, self.members("Employee"))
        self.assertIn(self.alice, self.members("team-Backend"))
        self.assertNotIn("CN=seojin.yun," + directory.PEOPLE, self.members("Employee"))
        self.db.modify(self.alice, {"userAccountControl": [(MODIFY_REPLACE, [512 | 65536])]})
        original = self.account()
        for status in ("leave", "active", "departed"):
            self.staff["alice"]["status"] = status
            self.prepare()
            self.seed()
            self.seed()
            expected = dict(original, control=original["control"] | (0 if status == "active" else 2))
            self.assertEqual(self.account(), expected)
            for name in ("Employee", "division-Technology", "department-Engineering", "team-Backend"):
                self.assertEqual(self.alice in self.members(name), status == "active")

    def test_rename_then_transfer_and_leave_with_the_same_ad_object(self):
        self.prepare()
        self.seed()
        original_id = self.account()["guid"]
        renamed = "CN=Alice Kim," + directory.PEOPLE
        self.db.modify_dn(self.alice, "CN=Alice Kim")
        # The LDAP double does not update linked attributes like AD does on rename.
        for name in ("Employee", "division-Technology", "department-Engineering", "team-Backend"):
            members = (self.members(name) - {self.alice}) | {renamed}
            self.db.modify(f"CN={name},{directory.GROUPS}", {"member": [(MODIFY_REPLACE, sorted(members))]})
        self.seed()
        self.assertEqual(self.account()["guid"], original_id)
        self.assertIn(renamed, self.members("team-Backend"))

        self.staff["alice"]["team"] = "Platform"
        self.prepare()
        self.seed()
        self.assertNotIn(renamed, self.members("team-Backend"))
        self.assertIn(renamed, self.members("team-Platform"))
        self.staff["alice"]["status"] = "leave"
        self.prepare()
        self.seed()
        for name in ("Employee", "division-Technology", "department-Engineering", "team-Platform"):
            self.assertNotIn(renamed, self.members(name))

    def test_disabled_at_first_install_and_return_without_recreating_account(self):
        self.staff["alice"]["status"] = "leave"
        self.contractor["status"] = "departed"
        self.prepare()
        self.seed()
        before = self.account()
        self.assertEqual(before["control"], 514)
        self.assertEqual(self.account("seojin.yun")["control"], 514)
        self.assertNotIn(self.alice, self.members("Employee"))
        self.assertFalse(self.members("team-Backend"))
        self.staff["alice"].update(status="active", team="Platform")
        self.prepare()
        self.seed()
        self.assertEqual(self.account(), dict(before, control=512))
        self.assertIn(self.alice, self.members("team-Platform"))

    def test_no_implicit_enrollment_or_reenabling_of_manually_disabled_people(self):
        self.db.add("CN=manual," + directory.PEOPLE, "user", dict(sAMAccountName="manual",
                    userAccountControl=512, userPrincipalName="manual@example.org"))
        self.prepare()
        self.seed()
        self.assertNotIn("CN=manual," + directory.PEOPLE, self.members("Employee"))
        self.db.modify(self.alice, {"userAccountControl": [(MODIFY_REPLACE, [514])]})
        with patch.object(self.db, "modify") as modify, self.assertRaisesRegex(ValueError, "disabled outside"):
            self.seed()
        modify.assert_not_called()
        self.assertEqual(self.account()["control"], 514)

    def test_leave_does_not_claim_an_existing_manual_suspension(self):
        self.prepare()
        self.seed()
        self.db.modify(self.alice, {"userAccountControl": [(MODIFY_REPLACE, [514])]})
        original = self.account()
        self.staff["alice"]["status"] = "leave"
        self.prepare()
        self.seed()
        self.seed()
        self.assertNotIn(self.alice, self.members("Employee"))
        self.assertNotIn(self.alice, self.members("team-Backend"))
        self.staff["alice"]["status"] = "active"
        self.prepare()
        with patch.object(self.db, "modify") as modify, self.assertRaisesRegex(ValueError, "disabled outside"):
            self.seed()
        modify.assert_not_called()
        self.assertEqual(self.account(), original)
        self.db.modify(self.alice, {"userAccountControl": [(MODIFY_REPLACE, [512])]})
        self.seed()
        self.assertIn(self.alice, self.members("Employee"))

    def test_retry_when_next_user_fails_after_a_confirmed_suspension(self):
        self.prepare()
        self.seed()
        self.staff["alice"]["status"] = "leave"
        self.prepare()
        original = self.account()
        update = directory.user

        def interrupted(db, parent, login, password, attributes):
            if login == "seojin.yun":
                raise ConnectionError("Next user failed")
            return update(db, parent, login, password, attributes)

        with patch.object(directory, "user", side_effect=interrupted), self.assertRaises(ConnectionError):
            self.seed()
        self.assertEqual(self.account()["control"], 514)
        self.seed()
        self.staff["alice"]["status"] = "active"
        self.prepare()
        self.seed()
        self.assertEqual(self.account(), original)

    def test_lost_disable_response_requires_review_on_return(self):
        self.prepare()
        self.seed()
        self.staff["alice"]["status"] = "leave"
        self.prepare()
        modify = self.db.modify

        def disconnected(dn, changes):
            modify(dn, changes)
            if dn == self.alice:
                raise ConnectionError("No confirmation from AD")

        with patch.object(self.db, "modify", side_effect=disconnected), self.assertRaises(ConnectionError):
            self.seed()
        self.assertEqual(self.account()["control"], 514)
        self.seed()
        self.assertNotIn(self.alice, self.members("Employee"))
        self.staff["alice"]["status"] = "active"
        self.prepare()
        with self.assertRaisesRegex(ValueError, "disabled outside"):
            self.seed()
        self.assertEqual(self.account()["control"], 514)

    def test_departure_on_leave_cannot_be_undone(self):
        self.staff["alice"]["status"] = "leave"
        self.prepare()
        self.seed()
        original = self.account()
        self.staff["alice"]["status"] = "departed"
        self.prepare()
        self.seed()
        self.assertEqual(self.account(), original)
        self.assertNotIn(self.alice, self.members("Employee"))
        self.staff["alice"]["status"] = "active"
        with self.assertRaisesRegex(ValueError, "departed login"):
            self.prepare()

    def test_return_waits_for_both_approved_and_candidate_application_groups(self):
        self.staff["alice"]["status"] = "leave"
        self.prepare()
        self.seed()
        candidate = self.kube / "candidate"
        candidate.mkdir()
        self.catalog["requests"]["access:VPN"]["directoryGroup"] = "Portal-New"
        (candidate / "permissions.json").write_text(json.dumps(self.catalog))
        self.db.add("CN=Portal-New," + directory.GROUPS, "group", {"sAMAccountName": "Portal-New"})
        self.staff["alice"]["status"] = "active"
        self.prepare()
        for group in ("Portal-VPN", "Portal-New"):
            with self.subTest(group=group):
                dn = f"CN={group},{directory.GROUPS}"
                self.db.modify(dn, {"member": [(MODIFY_ADD, [self.alice.lower()])]})
                with patch.object(self.db, "modify") as modify, patch.object(self.db, "add") as add:
                    with self.assertRaisesRegex(ValueError, f"alice.*{group}.*leave"):
                        self.seed()
                    modify.assert_not_called()
                    add.assert_not_called()
                self.assertEqual(self.account()["control"], 514)
                self.assertNotIn(self.alice, self.members("Employee"))
                self.db.modify(dn, {"member": [(MODIFY_REPLACE, [])]})
        self.db.add("CN=Portal-Other," + directory.GROUPS, "group",
                    {"sAMAccountName": "Portal-Other", "member": [self.alice]})
        self.seed()
        self.assertEqual(self.account()["control"], 512)
        self.assertIn(self.alice, self.members("Employee"))
        self.assertIn(self.alice, self.members("Portal-Other"))

    def test_application_members_read_only_once_for_concurrent_returns(self):
        self.staff["alice"]["status"] = self.contractor["status"] = "leave"
        self.prepare()
        with patch.object(self.db, "search", wraps=self.db.search) as search:
            def membership_reads():
                return [call for call in search.call_args_list
                        if "Portal-VPN" in call.args[1] and "member" in call.kwargs["attributes"]]

            self.seed()
            self.seed()
            self.assertFalse(membership_reads())
            self.staff["alice"]["status"] = self.contractor["status"] = "active"
            self.prepare()
            self.seed()
            self.seed()
            self.assertEqual(len(membership_reads()), 1)
        self.assertEqual(self.account()["control"], 512)
        self.assertEqual(self.account("seojin.yun")["control"], 512)

    def test_refuse_replaced_ad_account_before_modifying_anything(self):
        self.prepare()
        self.seed()
        self.db.modify(self.alice, {"objectGUID": [(MODIFY_REPLACE, [uuid4().bytes_le])]})
        with patch.object(self.db, "modify") as modify, self.assertRaisesRegex(ValueError, "missing or replaced"):
            self.seed()
        modify.assert_not_called()

    def test_refuse_existing_login_without_the_matching_employee_id(self):
        self.prepare()
        self.db.add(self.alice, "user", dict(sAMAccountName="alice", userAccountControl=512))
        with patch.object(self.db, "add") as add, self.assertRaisesRegex(ValueError, "employeeID"):
            self.seed()
        add.assert_not_called()

    def test_retry_after_account_was_disabled_before_membership_removal(self):
        self.prepare()
        self.seed()
        self.staff["alice"]["status"] = "leave"
        self.prepare()
        with patch.object(directory, "reconcile_teams", side_effect=ConnectionError), self.assertRaises(ConnectionError):
            self.seed()
        self.assertEqual(self.account()["control"], 514)
        self.assertIn(self.alice, self.members("Employee"))
        self.seed()
        self.assertNotIn(self.alice, self.members("Employee"))
        self.assertNotIn(self.alice, self.members("team-Backend"))

    def test_new_hire_can_retry_after_lost_add_response(self):
        self.prepare()
        self.seed()
        self.staff["new.hire"] = dict(self.staff["alice"], login="new.hire", employee_id="E9876")
        self.prepare()
        add = self.db.add

        def interrupt(dn, object_class, attributes):
            add(dn, object_class, attributes)
            raise ConnectionError("Lost add response")

        with patch.object(self.db, "add", side_effect=interrupt), self.assertRaises(ConnectionError):
            self.seed()
        original = self.account("new.hire")
        self.seed()
        self.assertEqual(original, self.account("new.hire"))
        self.assertIn("CN=new.hire," + directory.PEOPLE, self.members("Employee"))

    def test_retire_only_the_managed_admin_memberships(self):
        self.prepare()
        self.seed()
        self.assertEqual(self.members("RabbitMQ Administrators"), {"CN=admin," + directory.PEOPLE})
        self.db.modify("CN=Domain Admins," + self.builtin, {"member": [(MODIFY_ADD, [self.alice])]})
        self.staff["admin"]["status"] = "leave"
        self.prepare()
        self.seed()
        self.assertEqual(self.members("Domain Admins", self.builtin), {self.alice})
        self.assertFalse(self.members("Enterprise Admins", self.builtin))
        self.assertFalse(self.members("KC Realm Admin"))
        self.assertFalse(self.members("Grouper Admin"))
        self.assertFalse(self.members("RabbitMQ Administrators"))
