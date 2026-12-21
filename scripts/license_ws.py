"""Run inside Toolbox with a Grouper WS access token for the signed-in operator."""

import argparse
import http.client
import json
import os
from pathlib import Path
import sys
from uuid import UUID

IDENTIFIERS = {"sid": "objectSid", "guid": "objectGUID", "consistency-guid": "mS-DS-ConsistencyGuid"}


def seat_products():
  # Toolbox publishes this catalog to Grouper. Never grant from a pending policy.
  catalog = json.loads(Path("/var/lib/poc/kube/permissions.json").read_bytes())
  return {p["id"]: p for p in catalog["products"] if p.get("seats")}


def ws(path, operation, **fields):
  conn = http.client.HTTPConnection("grouper-web.grouper.svc.cluster.local", 8080, timeout=30)
  try:
    conn.request(
      "POST", f"/grouper/servicesRest/v7_10_001/{path}?grouperOidcConfigId=world",
      json.dumps({f"WsRest{operation}Request": fields}),
      {"Authorization": "Bearer " + os.environ["GROUPER_WS_TOKEN"], "Content-Type": "application/json"},
    )
    response = conn.getresponse()
    if not 200 <= response.status < 300 or response.getheader("X-Grouper-success") != "T":
      raise ValueError(f"{operation} failed (HTTP {response.status})")
    result = json.load(response)[f"Ws{operation}Results"]
    if result["resultMetadata"]["success"] != "T":
      raise ValueError(f"{operation} failed")
    return result
  finally:
    conn.close()


def assign(subject, service, seat, cents):
  # AddMember is separate from the attribute transaction. Reject invalid input before changing access.
  subject_id = subject.get("subjectId")
  if subject.get("subjectSourceId") != "ad" or not isinstance(subject_id, str) or str(UUID(subject_id)) != subject_id:
    raise ValueError("Expected a canonical AD Consistency GUID")
  product = seat_products().get(service)
  if not product:
    raise ValueError("Choose a service with a published seat policy")
  if seat not in product["seats"]:
    raise ValueError(f"Choose {', '.join(product['seats'])} for {service}")
  if type(cents) is not int or not 0 <= cents <= 2147483647:
    raise ValueError("Expected 0 to 2147483647 USD cents")
  free_view = product["fulfillment"] == "manual" and seat == "View"
  if free_view and cents != 0:
    raise ValueError("Figma View requires a zero monthly limit")
  group = {"groupName": product["group"]}
  added = ws("groups", "AddMember", wsGroupLookup=group, subjectLookups=[subject])
  (member,) = added["results"]
  if member["resultMetadata"]["success"] != "T":
    raise ValueError("Membership not confirmed")
  result = ws("memberships", "GetMemberships", wsGroupLookups=[group], wsSubjectLookups=[subject],
              memberFilter="Immediate", fieldName="members", enabled="T")
  (membership,) = result["wsMemberships"]
  (owner_group,) = result["wsGroups"]
  if (membership["membershipType"] != "immediate" or membership["listName"] != "members"
      or owner_group["name"] != group["groupName"] or owner_group["uuid"] != membership["groupId"]
      or membership["subjectSourceId"] != "ad" or membership["subjectId"] != subject["subjectId"]):
    raise ValueError("Unexpected membership")
  owner = {"uuid": membership["membershipId"]}
  expected = {"app:license:seatType": seat, "app:license:monthlyLimitCents": str(cents)}
  # The Grouper hook validates both values on each write. Clear the paid limit before selecting View.
  if free_view:
    expected = dict(reversed(expected.items()))
  batch = ws("attributeAssignments", "AssignAttributesBatch", txType="READ_WRITE_NEW",
             wsAssignAttributeBatchEntries=[{
               "attributeAssignType": "imm_mem", "wsOwnerMembershipLookup": owner,
               "wsAttributeDefNameLookup": {"name": name}, "attributeAssignOperation": "assign_attr",
               "attributeAssignValueOperation": "replace_values", "values": [{"valueSystem": value}],
             } for name, value in expected.items()])
  entries = batch["wsAssignAttributeBatchResultArray"]
  if len(entries) != 2 or any(entry["resultMetadata"]["success"] != "T" for entry in entries):
    raise ValueError("Attribute assignment failed")
  result = ws("attributeAssignments", "GetAttributeAssignments", attributeAssignType="imm_mem",
              wsOwnerMembershipLookups=[owner], enabled="T")
  actual = [(row["attributeDefNameName"], value["valueSystem"])
            for row in result.get("wsAttributeAssigns", []) if row["attributeDefNameName"] in expected
            and row["ownerMembershipId"] == membership["immediateMembershipId"]
            for value in row.get("wsAttributeAssignValues", [])]
  if sorted(actual) != sorted(expected.items()):
    raise ValueError("License read-back mismatch")
  print(f"Saved {service} membership in Grouper for {subject['subjectId']} ({seat}, {cents} USD cents/month).")
  if product["fulfillment"] == "groupBudget":
    print("The budget sync defaults to read-only. SCIM handles group access separately.")
  else:
    print("Create, approve and apply a Figma plan to update the seat ledger.")


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  commands = parser.add_subparsers(dest="command", required=True)
  for command, attribute in IDENTIFIERS.items():
    commands.add_parser(command, help=f"Read {attribute} when permitted").add_argument("login")
  update = commands.add_parser("set", help="Set a Grouper membership and monthly budget")
  update.add_argument("service", help="Service ID from the published seat policy")
  update.add_argument("login")
  update.add_argument("seat", help="Seat code from the published policy")
  update.add_argument("cents", type=int, help="0 to 2147483647 USD cents per month. Use 0 for Figma View.")
  args = parser.parse_args()
  if not os.environ.get("GROUPER_WS_TOKEN"):
    parser.error("GROUPER_WS_TOKEN is required")
  # Resolve a login once, then use the immutable ID for the entire membership update.
  attribute = IDENTIFIERS.get(args.command)
  fields = ["sAMAccountName", "mS-DS-ConsistencyGuid"]
  if attribute and attribute not in fields:
    fields.append(attribute)
  result = ws("subjects", "GetSubjects", subjectAttributeNames=fields,
              wsSubjectLookups=[{"subjectSourceId": "ad", "subjectIdentifier": args.login}])
  (person,) = result["wsSubjects"]
  values = dict(zip(result["subjectAttributeNames"], person["attributeValues"], strict=True))
  if (person.get("sourceId") != "ad" or values.get("sAMAccountName") != args.login.lower()
      or not person.get("id") or person["id"] != values.get("mS-DS-ConsistencyGuid")):
    raise ValueError("Grouper returned an unexpected AD identity")
  if attribute:
    print(values.get(attribute) or f"{args.command.upper()} unavailable")
    return
  subject = {"subjectSourceId": "ad", "subjectId": person["id"]}
  assign(subject, args.service, args.seat, args.cents)


if __name__ == "__main__":
  try:
    main()
  except (OSError, http.client.HTTPException, ValueError, KeyError, IndexError, TypeError) as error:
    sys.exit(f"REVIEW — {error}")
