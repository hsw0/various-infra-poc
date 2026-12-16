import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from ldap3 import MOCK_SYNC, MODIFY_ADD, Connection, Server

from bootstrap.directory import GROUPS, PEOPLE, find, reconcile_teams


class OrganizationMembershipTests(unittest.TestCase):
    def setUp(self):
        self.db = Connection(Server("mock"), client_strategy=MOCK_SYNC, raise_exceptions=True)
        self.db.bind()
        self.addCleanup(self.db.unbind)
        self.db.strategy.add_entry(GROUPS, {"objectClass": "organizationalUnit"})
        for name in ("alice", "manual"):
            self.db.add(f"CN={name},{PEOPLE}", "user", {"sAMAccountName": name})
        self.alice = f"CN=alice,{PEOPLE}"
        self.manual = f"CN=manual,{PEOPLE}"
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.state = Path(temp) / "directory-memberships.json"
        add = self.db.add

        def add_group(dn, object_class, attributes):
            return add(dn, object_class, {**attributes, "objectGUID": uuid4().bytes_le})

        self.enterContext(patch.object(self.db, "add", side_effect=add_group))

    def add_group(self, name, *members):
        self.db.add(f"CN={name},{GROUPS}", "group", {"sAMAccountName": name, "member": list(members)})

    def members(self, name):
        return set(find(self.db, GROUPS, name).member.values)

    def reconcile(self, teams=None):
        reconcile_teams(self.db, teams or {}, self.state)

    def test_move_last_roster_member_without_removing_manual_memberships(self):
        self.add_group("team-Unmanaged", self.alice)
        self.add_group("Grouper Admin", self.alice)
        self.reconcile({"team-Old": {self.alice}, "department-Old": {self.alice}})
        self.db.modify(f"CN=department-Old,{GROUPS}", {"member": [(MODIFY_ADD, [self.manual])]})

        self.reconcile({"team-New": {self.alice}})
        self.reconcile({"team-New": {self.alice}})

        self.assertEqual(self.members("team-Old"), set())
        self.assertEqual(self.members("department-Old"), {self.manual})
        self.assertEqual(self.members("team-New"), {self.alice})
        self.assertEqual(self.members("team-Unmanaged"), {self.alice})
        self.assertEqual(self.members("Grouper Admin"), {self.alice})

    def test_adopt_existing_members_from_current_roster_on_upgrade(self):
        self.add_group("team-Legacy", self.alice, self.manual)
        self.reconcile({"team-Legacy": {self.alice}})
        self.reconcile()
        self.assertEqual(self.members("team-Legacy"), {self.manual})

    def test_keep_group_recreated_manually_with_the_same_name(self):
        self.reconcile({"team-Recreated": {self.alice}})
        self.db.delete(f"CN=team-Recreated,{GROUPS}")
        self.add_group("team-Recreated", self.alice)
        self.reconcile()
        self.assertEqual(self.members("team-Recreated"), {self.alice})

    def test_retry_after_ldap_applied_the_change_but_client_lost_the_response(self):
        modify = self.db.modify

        def apply_then_disconnect(*args, **kwargs):
            modify(*args, **kwargs)
            raise ConnectionError("LDAP response lost")

        with patch.object(self.db, "modify", side_effect=apply_then_disconnect):
            with self.assertRaises(ConnectionError):
                self.reconcile({"team-Interrupted": {self.alice}})
        self.reconcile()
        self.assertEqual(self.members("team-Interrupted"), set())
