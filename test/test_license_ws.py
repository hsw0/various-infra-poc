import unittest
from pathlib import Path
from unittest.mock import patch

from bootstrap import permissions
from scripts import license_ws


class MembershipBatchTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    catalog = permissions.load(Path(__file__).resolve().parents[1] / "portal/config/permissions.yaml")
    cls.products = {product["id"]: product for product in catalog["products"] if product.get("seats")}
    cls.products["forecast"] = {"fulfillment": "groupBudget", "group": "app:forecast:users", "seats": {"View": {}}}

  def setUp(self):
    self.enterContext(patch.object(license_ws, "seat_products", return_value=self.products))
    self.guid = "0055ddcc-4455-6677-8899-aabbccddeeff"
    self.subject = {"subjectSourceId": "ad", "subjectId": self.guid}
    self.lookup = {"subjectSourceId": "ad", "subjectIdentifier": "alice"}
    self.directory = {
      "subjectAttributeNames": ["sAMAccountName", "mS-DS-ConsistencyGuid"],
      "wsSubjects": [{"sourceId": "ad", "id": self.guid, "attributeValues": ["alice", self.guid]}],
    }
    self.success = {"resultMetadata": {"success": "T"}}
    self.member = dict(self.subject, membershipType="immediate", listName="members", groupId="group",
                       membershipId="m!list", immediateMembershipId="m", memberId="other")
    self.batch = [self.success, self.success]
    self.attrs = [
      {"ownerMembershipId": "m", "attributeDefNameName": "app:license:" + name,
       "wsAttributeAssignValues": [{"valueSystem": value}]}
      for name, value in [("seatType", "Enterprise"), ("monthlyLimitCents", "6000")]
    ]
    self.responses = [
      {"results": [self.success]},
      {"wsMemberships": [self.member], "wsGroups": [{"name": "app:chatgpt:users", "uuid": "group"}]},
      {"wsAssignAttributeBatchResultArray": self.batch},
      {"wsAttributeAssigns": self.attrs},
    ]

  def assign(self, service="chatgpt", seat="Enterprise", cents=6000):
    with patch.object(license_ws, "ws", side_effect=self.responses) as ws, patch("builtins.print"):
      license_ws.assign(self.subject, service, seat, cents)
      return ws.call_args_list

  def test_transaction_and_readback(self):
    calls = self.assign()
    self.assertEqual(calls[0].kwargs["wsGroupLookup"], {"groupName": "app:chatgpt:users"})
    self.assertEqual(calls[2].kwargs["txType"], "READ_WRITE_NEW")
    entries = calls[2].kwargs["wsAssignAttributeBatchEntries"]
    self.assertEqual([row["values"][0]["valueSystem"] for row in entries], ["Enterprise", "6000"])
    for row in entries:
      self.assertEqual(row["attributeAssignType"], "imm_mem")
      self.assertEqual(row["attributeAssignValueOperation"], "replace_values")
      self.assertEqual(row["wsOwnerMembershipLookup"], {"uuid": "m!list"})
    self.assertEqual(calls[3].kwargs["wsOwnerMembershipLookups"], [{"uuid": "m!list"}])

  def test_figma_write_order_and_limits(self):
    self.responses[1]["wsGroups"][0]["name"] = "app:figma:users"
    for seat, cents in [("View", 0), ("Collab", 500), ("Dev", 1500), ("Full", 2147483647)]:
      with self.subTest(seat=seat):
        self.attrs[0]["wsAttributeAssignValues"][0]["valueSystem"] = seat
        self.attrs[1]["wsAttributeAssignValues"][0]["valueSystem"] = str(cents)
        calls = self.assign("figma", seat, cents)
        self.assertEqual(calls[0].kwargs["wsGroupLookup"], {"groupName": "app:figma:users"})
        entries = calls[2].kwargs["wsAssignAttributeBatchEntries"]
        expected = ["0", "View"] if seat == "View" else [seat, str(cents)]
        self.assertEqual([row["values"][0]["valueSystem"] for row in entries], expected)

  def test_budget_service_can_offer_a_paid_view_seat(self):
    self.responses[1]["wsGroups"][0]["name"] = "app:forecast:users"
    self.attrs[0]["wsAttributeAssignValues"][0]["valueSystem"] = "View"
    calls = self.assign("forecast", "View")
    self.assertEqual(calls[0].kwargs["wsGroupLookup"], {"groupName": "app:forecast:users"})
    entries = calls[2].kwargs["wsAssignAttributeBatchEntries"]
    self.assertEqual([row["values"][0]["valueSystem"] for row in entries], ["View", "6000"])

  def test_invalid_input_never_adds_a_member(self):
    for service, seat, cents in [
      ("chatgpt", "View", 0), ("figma", "Enterprise", 100), ("figma", "View", 1),
      ("figma", "dev", 1500), ("chatgpt", "Enterprise", -1), ("figma", "Dev", 2147483648),
      ("figma", "Full", 1.5), ("other", "Full", 100),
    ]:
      with self.subTest(service=service, seat=seat, cents=cents), patch.object(license_ws, "ws") as ws:
        with self.assertRaises(ValueError):
          license_ws.assign(self.subject, service, seat, cents)
        ws.assert_not_called()

  def test_invalid_subject_never_adds_a_member(self):
    for subject in [dict(self.subject, subjectSourceId="other"), dict(self.subject, subjectId=" "),
                    dict(self.subject, subjectId="alice"), dict(self.subject, subjectId=self.guid.upper())]:
      with self.subTest(subject=subject), patch.object(license_ws, "ws") as ws:
        with self.assertRaises(ValueError):
          license_ws.assign(subject, "chatgpt", "Enterprise", 0)
        ws.assert_not_called()

  def test_wrong_service(self):
    with self.assertRaisesRegex(ValueError, "Unexpected membership"):
      self.assign("figma", "Dev", 1500)

  def test_wrong_membership(self):
    self.member["membershipType"] = "effective"
    with self.assertRaisesRegex(ValueError, "Unexpected membership"):
      self.assign()

  def test_partial_failure(self):
    self.batch[1] = {"resultMetadata": {"success": "F"}}
    with self.assertRaisesRegex(ValueError, "assignment failed"):
      self.assign()

  def test_duplicate_or_missing_value(self):
    self.attrs[1]["wsAttributeAssignValues"] *= 2
    with self.assertRaisesRegex(ValueError, "read-back"):
      self.assign()
    self.attrs.pop()
    with self.assertRaisesRegex(ValueError, "read-back"):
      self.assign()

  def test_ad_identifiers(self):
    for command, attribute, value in [
      ("sid", "objectSid", "S-1-5-21-1-2-3-4"),
      ("guid", "objectGUID", "00112233-4455-6677-8899-aabbccddeeff"),
      ("consistency-guid", "mS-DS-ConsistencyGuid", self.guid),
      ("sid", "objectSid", None), ("guid", "objectGUID", None),
    ]:
      fields = ["sAMAccountName", "mS-DS-ConsistencyGuid"]
      result = {"subjectAttributeNames": fields,
                "wsSubjects": [{"sourceId": "ad", "id": self.guid, "attributeValues": ["alice", self.guid]}]}
      if attribute not in fields:
        fields.append(attribute)
        result["wsSubjects"][0]["attributeValues"].append(value)
      with self.subTest(command=command, value=value), patch.dict("os.environ", GROUPER_WS_TOKEN="test"), \
          patch("sys.argv", ["license_ws", command, "alice"]), \
          patch.object(license_ws, "ws", return_value=result) as ws, patch("builtins.print") as output:
        license_ws.main()
        ws.assert_called_once_with("subjects", "GetSubjects", subjectAttributeNames=fields,
                                   wsSubjectLookups=[self.lookup])
        output.assert_called_once_with(value or f"{command.upper()} unavailable")

  def test_cli_resolves_login_once_and_pins_membership_to_guid(self):
    with patch.dict("os.environ", GROUPER_WS_TOKEN="test"), \
        patch("sys.argv", ["license_ws", "set", "chatgpt", "alice", "Enterprise", "6000"]), \
        patch.object(license_ws, "ws", side_effect=[self.directory, *self.responses]) as ws, patch("builtins.print"):
      license_ws.main()
    calls = ws.call_args_list
    self.assertEqual(calls[0].kwargs["wsSubjectLookups"], [self.lookup])
    self.assertEqual(calls[1].kwargs["subjectLookups"], [self.subject])
    self.assertEqual(calls[2].kwargs["wsSubjectLookups"], [self.subject])

  def test_cli_stops_before_assignment_on_mismatched_directory_identity(self):
    person, = self.directory["wsSubjects"]
    for bad in [[], [person, person], [dict(person, sourceId="other")],
                [dict(person, attributeValues=["bob", self.guid])], [dict(person, id="alice")],
                [dict(person, attributeValues=["alice", self.guid, "unexpected"])],
                [dict(person, attributeValues=["alice", ""])]]:
      self.directory["wsSubjects"] = bad
      with self.subTest(bad=bad), patch.dict("os.environ", GROUPER_WS_TOKEN="test"), \
          patch("sys.argv", ["license_ws", "set", "chatgpt", "alice", "Enterprise", "6000"]), \
          patch.object(license_ws, "ws", return_value=self.directory) as ws:
        with self.assertRaises(ValueError):
          license_ws.main()
        ws.assert_called_once()
