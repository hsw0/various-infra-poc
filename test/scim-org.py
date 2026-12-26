"""Check Slack roster sync and app-specific SCIM groups without changing memberships."""

import argparse
import csv
from functools import cache
from itertools import permutations
import json
from pathlib import Path
import ssl
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener
from uuid import UUID

from poc_runtime import runtime

root = Path(__file__).resolve().parents[1]
enterprise_schema = "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"


def connect(directory):
  workspace, token_file = directory["workspace"], "scim-" + directory["service"] + "-token"
  return f"https://scim.poc.localhost:8443/ws/{workspace}/scim/v2", runtime(token_file).decode().strip()


@cache
def http():
  tls = ssl.create_default_context(cadata=runtime("gateway-ca").decode())
  return build_opener(ProxyHandler({}), HTTPSHandler(context=tls))


def page(connection, resource, **params):
  base, token = connection
  request = Request(f"{base}/{resource}?{urlencode(params)}", headers={"Authorization": f"Bearer {token}"})
  with http().open(request, timeout=10) as response:
    return json.load(response)


@cache
def staff():
  with (root / "ad/mounts/staff.psv").open(encoding="utf-8") as source:
    return {row["login"]: row for row in csv.DictReader(source, delimiter="|")}


def check_profile(user, row):
  profile = {
    "displayName": row["display"],
    "name": {"givenName": row["given"], "familyName": row["family"]},
    "emails": [{"value": f'{row["login"]}@example.org', "type": "work", "primary": True}],
    "active": True,
    "title": row["title"],
    "userType": row["job_family"],
    enterprise_schema: {"department": row["department"]},
  }
  for field, value in profile.items():
    assert user.get(field) == value, f"Unexpected profile field: {field}"
  assert enterprise_schema in user["schemas"] and user.get("externalId")


def rows(connection, resource, key):
  items = {}
  while True:
    listing = page(connection, resource, startIndex=len(items) + 1, count=100)
    entries = listing.get("Resources") or []
    for item in entries:
      assert item[key] not in items, f"Duplicate {resource}"
      items[item[key]] = item
    if len(items) == listing["totalResults"]:
      return items
    assert entries and len(items) < listing["totalResults"], f"Incomplete {resource}"


def check_slack(connection):
  users = rows(connection, "Users", "userName")
  expected = {login for login, row in staff().items() if row["status"] == "active"}
  # A person already on leave at first installation may never have had a Slack account.
  assert expected <= users.keys() <= staff().keys(), "Unexpected Slack roster"
  assert len({UUID(user["externalId"]) for user in users.values()}) == len(users)
  for login, user in users.items():
    if login in expected:
      check_profile(user, staff()[login])
    else:
      assert user.get("active") is False, f"Expected inactive Slack account for {login}"
  groups = rows(connection, "Groups", "displayName")
  assert groups.keys() == {"access:org:Employee"}, "Only Employee belongs in Slack"
  members = groups["access:org:Employee"].get("members", [])
  assert {member["value"] for member in members} == {users[login]["id"] for login in expected}
  return users


def access_groups(policy):
  expected = {
    details["service"]: {name for name, request in policy["requests"].items() if target in request["targets"]}
    for target, details in policy["directories"].items() if details["service"] != "slack"
  }
  for product in policy["products"]:
    if product.get("fulfillment") == "groupBudget":
      expected[product["id"]].add(product["group"])
  return expected


def check_access(connection, expected, roster, admin_grants):
  groups = rows(connection, "Groups", "displayName")
  assert groups.keys() == expected, "Unexpected access groups"
  assert len({UUID(group["externalId"]) for group in groups.values()}) == len(expected)
  members = {item["value"] for group in groups.values() for item in group.get("members") or []}
  users = rows(connection, "Users", "userName")
  assert members <= {user["id"] for user in users.values()}, "Dangling access membership"
  if admin_grants is not None:
    # seed.gsh grants every requestable permission to admin. Paid seats are separate.
    granted = expected & admin_grants
    assert users.keys() == ({"admin"} if granted else set()), f"Unexpected initial users for {expected}"
    for name, group in groups.items():
      actual = {m["value"] for m in group.get("members") or []}
      assert actual == ({users["admin"]["id"]} if name in granted else set()), f"Unexpected initial members of {name}"
  # A user may have no memberships after returning their last grant. The ID must still be local.
  for login, user in users.items():
    assert login in roster, f"Missing Slack profile for {login}"
    assert user["externalId"] == roster[login]["externalId"]
    assert user["id"] not in (roster[login]["id"], user["externalId"])
    if staff()[login]["status"] != "active":
      assert user.get("active") is False and user["id"] not in members, f"Expected inactive account for {login}"
      continue
    assert user["active"], f"Expected active employee account for {login}"
    if user["id"] in members:
      check_profile(user, staff()[login])
  return {user["id"] for user in users.values()}


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--fresh", action="store_true", help="Check only the initial admin grants are present")
  args = parser.parse_args()
  policy = json.loads(runtime("permissions"))
  connections = {directory["service"]: connect(directory) for directory in policy["directories"].values()}
  for (base, _), (_, other_token) in permutations(connections.values(), 2):
    try:
      page((base, other_token), "Groups", count=1)
    except HTTPError as error:
      assert error.code == 401, error
      error.close()
    else:
      raise AssertionError(f"{base} accepted the other workspace's token")

  expected = access_groups(policy)
  admin_grants = None
  if args.fresh:
    admin_grants = set(policy["requests"]) if staff().get("admin", {}).get("status") == "active" else set()
  deadline = time.monotonic() + 420
  while True:
    try:
      roster = check_slack(connections["slack"])
      accounts = {name: check_access(connections[name], groups, roster, admin_grants) for name, groups in expected.items()}
      break
    except AssertionError:
      if time.monotonic() >= deadline:
        raise
      time.sleep(5)
  assert len(set().union(*accounts.values())) == sum(map(len, accounts.values())), "Shared SCIM user ID"
  counts = ", ".join(f"{name}: {len(ids)}" for name, ids in accounts.items())
  print(f"Verified workspace isolation, {len(roster)} Slack accounts and app account counts ({counts})")


if __name__ == "__main__":
  main()
