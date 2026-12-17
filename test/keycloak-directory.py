"""Check federated users and inherited world realm roles against the AD fixture."""

import csv
import json
from keycloak_admin import admin_token, root, world_request

token = admin_token()


def get(path):
  with world_request(token, "/" + path) as response:
    return json.load(response)


def user(login):
  (record,) = get("users?exact=true&username=" + login)
  return get("users/" + record["id"])


def groups(record):
  return {group["path"] for group in get("users/" + record["id"] + "/groups")}


(ad,) = get("components?type=org.keycloak.storage.UserStorageProvider")
assert ad["name"] == "DIRECTORY.POC.TEST"
ldap_mappers = get("components?parent=" + ad["id"])
(mapper,) = (m for m in ldap_mappers if m["providerId"] == "group-ldap-mapper")
assert mapper["name"] == "groups"
(status_mapper,) = (m for m in ldap_mappers if m["providerId"] == "msad-user-account-control-mapper")
assert status_mapper["config"]["always.read.enabled.value.from.ldap"] == ["true"]
assert ad["config"]["useKerberosForPasswordAuthentication"] == ["true"]
assert ad["config"]["serverPrincipal"] == ["HTTP/sso.poc.localhost@DIRECTORY.POC.TEST"]
assert ad["config"]["keyTab"] == ["/run/secrets/keytabs/keycloak.keytab"]
assert not ad["config"].get("krbPrincipalAttribute")

with (root / "ad/mounts/staff.psv").open(encoding="utf-8") as roster:
  for row in csv.DictReader(roster, delimiter="|"):
    record = user(row["login"])
    assert record["attributes"]["displayName"] == [row["display"]], row["login"]
    assert (record["firstName"], record["lastName"], record["email"]) == (
      row["given"],
      row["family"],
      row["login"] + "@example.org",
    ), row["login"]
    assert groups(record) == {
      "/ldap/" + level + "-" + row[level] for level in ("division", "department", "team")
    } | {"/ldap/Employee"}, row["login"]

admin = user("admin")
assert groups(admin) == {"/ldap/KC Realm Admin", "/ldap/Grouper Admin", "/ldap/Employee"}
with (root / "ad/mounts/contractors.psv").open(encoding="utf-8") as roster:
  for row in csv.DictReader(roster, delimiter="|"):
    record = user(row["login"])
    assert record["email"] == row["login"] + "@xwf.example.org"
    assert "/ldap/Employee" not in groups(record)
(client,) = get("clients?clientId=realm-management")
roles_path = "/role-mappings/clients/" + client["id"]
group = get("group-by-path/ldap/KC%20Realm%20Admin")
assert "realm-admin" in {r["name"] for r in get("groups/" + group["id"] + roles_path)}
assert not get("users/" + admin["id"] + roles_path)
print("World directory profiles, organization memberships and group role mapping verified")
