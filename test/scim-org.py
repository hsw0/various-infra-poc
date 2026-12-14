"""Check scheduled organization provisioning against the running demo stack."""

import csv
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener
from uuid import UUID

from poc_runtime import runtime

root = Path(__file__).resolve().parents[1]
targets = {
  "IAM Identity Center": ("c3c2b806-418b-4e41-8643-02427334327c", "scim-token"),
  "WorkOS": ("164c630f-4f2a-45e3-914f-e2b77be139a5", "scim-workos-token"),
}
connections = {
  name: (f"https://scim.poc.localhost:8443/ws/{workspace}/scim/v2", runtime(token_file).decode().strip())
  for name, (workspace, token_file) in targets.items()
}
tls = ssl.create_default_context(cadata=runtime("gateway-ca").decode())
http = build_opener(ProxyHandler({}), HTTPSHandler(context=tls))
enterprise_schema = "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"


def lookup(connection, resource, field, value):
  base, token = connection
  query = urlencode({"filter": f'{field} eq "{value}"'})
  request = Request(f"{base}/{resource}?{query}", headers={"Authorization": f"Bearer {token}"})
  with http.open(request, timeout=10) as response:
    return json.load(response)["Resources"]


def check_org(connection):
  with (root / "ad/mounts/staff.psv").open(encoding="utf-8") as source:
    rows = list(csv.DictReader(source, delimiter="|"))
  expected = {}
  user_external_ids = set()
  users_by_name = {}
  for row in rows:
    users = lookup(connection, "Users", "userName", row["login"])
    assert len(users) == 1, row["login"]
    user = users[0]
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
      assert user.get(field) == value, (row["login"], field, user.get(field), value)
    assert enterprise_schema in user["schemas"], row["login"]
    assert user.get("externalId"), row["login"]
    user_external_ids.add(UUID(user["externalId"]))
    users_by_name[row["login"]] = (user["id"], user["externalId"])
    for level in ("division", "department", "team"):
      name = f"access:org:{level}-{row[level]}"
      expected.setdefault(name, set()).add(user["id"])
  assert len(user_external_ids) == len(rows), "Duplicate user externalId"
  group_external_ids = set()
  groups_by_name = {}
  for name, ids in expected.items():
    groups = lookup(connection, "Groups", "displayName", name)
    assert len(groups) == 1, name
    group = groups[0]
    assert group.get("externalId"), name
    group_external_ids.add(UUID(group["externalId"]))
    groups_by_name[name] = (group["id"], group["externalId"])
    assert {member["value"] for member in group.get("members", [])} == ids, name
  assert len(group_external_ids) == len(expected), "Duplicate group externalId"
  assert not lookup(connection, "Groups", "displayName", "access:org:Grouper-Admin")
  return users_by_name, groups_by_name


def ad(*args):
  engine = os.getenv("CONTAINER_ENGINE", "docker")
  subprocess.run([engine, "compose", "exec", "-T", "ad", "samba-tool", "group", *args], cwd=root, check=True)


def await_team(connection, name, expected):
  deadline = time.monotonic() + 420
  while time.monotonic() < deadline:
    groups = lookup(connection, "Groups", "displayName", "access:org:" + name)
    if expected is None:
      if not groups:
        return
    elif len(groups) == 1 and {m["value"] for m in groups[0].get("members", [])} == expected:
      return groups[0]
    time.sleep(5)
  raise TimeoutError(f"SCIM did not converge for {name}")


iam, workos = connections.values()
for (base, _), (_, other_token) in ((iam, workos), (workos, iam)):
  try:
    lookup((base, other_token), "Groups", "displayName", "access:VPN")
  except HTTPError as error:
    assert error.code == 401, error
    error.close()
  else:
    raise AssertionError(f"{base} accepted the other workspace's token")

deadline = time.monotonic() + 420
while True:
  try:
    iam_users, iam_groups = check_org(iam)
    workos_users, workos_groups = check_org(workos)
    break
  except AssertionError:
    if time.monotonic() >= deadline:
      raise
    time.sleep(5)
for iam_resources, workos_resources in ((iam_users, workos_users), (iam_groups, workos_groups)):
  assert iam_resources.keys() == workos_resources.keys()
  for name, (iam_id, external_id) in iam_resources.items():
    workos_id, workos_external_id = workos_resources[name]
    assert iam_id != workos_id and external_id == workos_external_id, name
print(f"Verified token isolation and matching profiles for {len(iam_users)} users and {len(iam_groups)} groups in both workspaces", flush=True)

name = "team-Test-" + secrets.token_hex(6)
ad("add", name, "--groupou=OU=Groups,OU=World")
try:
  ad("addmembers", name, "minji.kim")
  members = [(iam, iam_users["minji.kim"][0]), (workos, workos_users["minji.kim"][0])]
  for connection, member_id in members:
    await_team(connection, name, {member_id})

  base, token = workos
  member_id = workos_users["minji.kim"][0]
  team = await_team(workos, name, {member_id})
  patch = {
    "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
    "Operations": [{"op": "remove", "path": f'members[value eq "{member_id}"]'}],
  }
  request = Request(
    f'{base}/Groups/{team["id"]}', method="PATCH", data=json.dumps(patch).encode(),
    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/scim+json"},
  )
  with http.open(request, timeout=10) as response:
    # The PATCH response captures the removal even if a full sync immediately repairs it.
    removed = json.load(response)
    assert removed["id"] == team["id"]
    assert not removed.get("members"), removed
  restored = await_team(workos, name, {member_id})
  assert restored["id"] == team["id"], restored

  ad("removemembers", name, "minji.kim")
  for connection in (iam, workos):
    await_team(connection, name, set())
finally:
  ad("delete", name)
for connection in (iam, workos):
  await_team(connection, name, None)
print("Verified group creation and removal in both workspaces and WorkOS membership repair")
