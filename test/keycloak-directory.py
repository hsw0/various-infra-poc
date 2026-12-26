"""Check federated users and inherited world realm roles against the AD fixture."""

import csv
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from uuid import UUID

from keycloak_admin import admin_token, root, world_request
from poc_runtime import runtime

sys.path.insert(0, str(root))
from bootstrap import tool_clients

token = admin_token()
directory_groups = json.loads(os.environ.get("AD_GROUP_IDS", "{}"))
# directory.sh also supplies the UUIDs decoded directly from the AD bytes.
identifiers = {}
for line in os.getenv("AD_IDENTIFIERS", "").splitlines():
  login, _, _, _, consistency_guid = line.split()
  identifiers[login] = consistency_guid
requests = json.loads(runtime("permissions"))["requests"]
applications = {item["name"]: item for item in requests.values() if "directoryGroup" in item and "client" in item}
tool_paths = {"/ldap/" + item["directoryGroup"] for item in applications.values()}
config = Path(os.environ.get("POC_CONFIG_ROOT", root))
catalog = tool_clients.render(applications, config / "keycloak/mounts")
tools = {client["clientId"]: client for client in catalog["clients"]}
homes = {
  "backstage": ("업무 도구", "https://backstage.poc.localhost:8443/grouper"),
  "grouper": ("Grouper", "https://grouper.poc.localhost:8443/grouper/"),
  "shedding-client": ("Gateway 요청 한도 데모", "https://app.poc.localhost:8443/ingest"),
  "kubernetes": ("Kubernetes", "https://headlamp.poc.localhost:8443/"),
  "aspire-dashboard": ("Aspire", "https://aspire.poc.localhost:8443/"),
  "scim-ui": ("SCIM 관리 UI", "https://scim.poc.localhost:8443/"),
  **{item["client"]: (name, item["url"]) for name, item in applications.items()},
}


def get(path):
  global token
  # Walking every AD user and group can outlast the master realm's access token.
  for retry in (False, True):
    try:
      with world_request(token, "/" + path) as response:
        return json.load(response)
    except HTTPError as error:
      if error.code != 401 or retry:
        raise
      error.close()
      token = admin_token()


def user(login):
  (record,) = get("users?exact=true&username=" + login)
  profile = get("users/" + record["id"])
  assert profile["federationLink"] == ad["id"], login
  attributes = profile["attributes"]
  (immutable,) = attributes["mS-DS-ConsistencyGuid"]
  assert str(UUID(immutable)) == immutable, login
  assert attributes["LDAP_ID"] == [immutable], login
  if identifiers:
    assert identifiers[login] == immutable, login
  return profile


def groups(record):
  return {group["path"] for group in get("users/" + record["id"] + "/groups")}


def app_roles(group_name):
  group = get("group-by-path/ldap/" + quote(group_name))
  if directory_groups:
    assert group["id"] == directory_groups[group_name], group_name
  clients = get("groups/" + group["id"] + "/role-mappings").get("clientMappings", {})
  return {client: {role["name"] for role in mappings["mappings"]}
          for client, mappings in clients.items() if client in homes}


def scope_roles(app, target):
  path = f"clients/{clients[app]['id']}/scope-mappings/clients/{clients[target]['id']}"
  return {r["name"] for r in get(path)}


(ad,) = get("components?type=org.keycloak.storage.UserStorageProvider")
assert ad["name"] == "DIRECTORY.POC.TEST"
ldap_mappers = get("components?parent=" + ad["id"])
(mapper,) = (m for m in ldap_mappers if m["providerId"] == "group-ldap-mapper")
assert mapper["name"] == "groups"
assert mapper["config"]["mode"] == ["READ_ONLY"]
(status_mapper,) = (m for m in ldap_mappers if m["providerId"] == "msad-user-account-control-mapper")
assert status_mapper["config"]["always.read.enabled.value.from.ldap"] == ["true"]
assert ad["config"]["editMode"] == ["READ_ONLY"]
assert ad["config"]["uuidLDAPAttribute"] == ["mS-DS-ConsistencyGuid"]
assert ad["config"]["customUserSearchFilter"] == ["(mS-DS-ConsistencyGuid=*)"]
assert ad["config"]["cachePolicy"] == ["NO_CACHE"]
assert ad["config"]["useKerberosForPasswordAuthentication"] == ["true"]
assert ad["config"]["serverPrincipal"] == ["HTTP/sso.poc.localhost@DIRECTORY.POC.TEST"]
assert ad["config"]["keyTab"] == ["/run/secrets/keytabs/keycloak.keytab"]
assert not ad["config"].get("krbPrincipalAttribute")

defaults = {scope["name"]: scope for scope in get("default-default-client-scopes")}
assert {"basic", "subject-from-ConsistencyGuid", "email", "profile", "roles"} <= defaults.keys()
assert {"grouper-ws", "kc-admin-api"}.isdisjoint(defaults)
assert {"AuthnContextClassRef", "role_list", "saml_organization"} <= defaults.keys()
assert not get("default-optional-client-scopes")
profile_scope = defaults["profile"]
profile_mappers = get("client-scopes/" + profile_scope["id"] + "/protocol-mappers/models")
assert any(mapper["config"].get("claim.name") == "preferred_username" and
           mapper["config"].get("id.token.claim") == "true" for mapper in profile_mappers)
clients = {client["clientId"]: client for client in get("clients")}
optional = {"backstage": {"grouper-ws", "kc-admin-api"}, "grouper": {"grouper-ws"}}
for app, (name, home) in homes.items():
  client = clients[app]
  assert client["protocol"] == "openid-connect" and client["alwaysDisplayInConsole"], app
  assert (client["name"], client["baseUrl"]) == (name, home), app
  assert client["standardFlowEnabled"], app
  assert {"basic", "subject-from-ConsistencyGuid", "profile"} <= set(client["defaultClientScopes"]), app
  assert {"grouper-ws", "kc-admin-api"}.isdisjoint(client["defaultClientScopes"]), app
  assert set(client.get("optionalClientScopes", [])) == optional.get(app, set()), app
  mappers = get("clients/" + client["id"] + "/evaluate-scopes/protocol-mappers")
  assert any(m.get("containerName") == "subject-from-ConsistencyGuid" for m in mappers), app
  assert not any(m["protocolMapper"].endswith("-pairwise-sub-mapper") for m in mappers), app
  for field in ("directAccessGrantsEnabled", "implicitFlowEnabled", "serviceAccountsEnabled", "fullScopeAllowed"):
    assert client[field] is False, (app, field)
  if app not in tools:
    assert client["attributes"]["pkce.code.challenge.method"] == "S256", app
    continue
  # Native OIDC clients have their own callbacks, PKCE settings and token lifetimes.
  expected = tools[app]
  assert client["publicClient"] == expected["publicClient"], app
  assert set(client["redirectUris"]) == set(expected["redirectUris"]), app
  for key in ("pkce.code.challenge.method", "access.token.lifespan", "post.logout.redirect.uris"):
    assert client["attributes"].get(key) == expected.get("attributes", {}).get(key), (app, key)
  group_name = applications[name]["directoryGroup"]
  assert app_roles(group_name) == {app: {"signin"}}, group_name
gateway_roles = get("clients/" + clients["shedding-client"]["id"] + "/roles")
assert "signin" not in {role["name"] for role in gateway_roles}
employee_apps = homes.keys() - {"scim-ui", "shedding-client"} - tools.keys()
assert app_roles("Employee") == {app: {"signin"} for app in employee_apps}
assert app_roles("KC Realm Admin") == {"scim-ui": {"signin"}}
if "rabbitmq" in clients:
  assert app_roles("RabbitMQ Administrators") == {"rabbitmq": {"signin", "administrator"}}
if "openbao" in clients:
  assert app_roles("OpenBao Administrators") == {"openbao": {"signin", "administrator"}}
if directory_groups:
  assert len(set(directory_groups.values())) == len(directory_groups)
  assert set(directory_groups.values()).isdisjoint(identifiers.values())
  for name, group_id in directory_groups.items():
    group = get("groups/" + group_id)
    assert group["name"] == name and group["path"] == "/ldap/" + name, name
  members = get("groups/" + directory_groups["Employee"] + "/members?max=1000")
  assert {member["username"] for member in members} == {
    row["login"] for row in csv.DictReader((root / "ad/mounts/staff.psv").read_text().splitlines(), delimiter="|")
    if row["status"] == "active"
  }

with (root / "ad/mounts/staff.psv").open(encoding="utf-8") as roster:
  for row in csv.DictReader(roster, delimiter="|"):
    record = user(row["login"])
    assert record["attributes"]["displayName"] == [row["display"]], row["login"]
    assert (record["firstName"], record["lastName"], record["email"]) == (
      row["given"],
      row["family"],
      row["login"] + "@example.org",
    ), row["login"]
    active = row["status"] == "active"
    assert record["enabled"] == active, row["login"]
    expected = {
      "/ldap/" + level + "-" + row[level] for level in ("division", "department", "team")
    } | {"/ldap/Employee"}
    if row["login"] == "admin":
      expected.update({"/ldap/KC Realm Admin", "/ldap/Grouper Admin", "/ldap/RabbitMQ Administrators",
                       "/ldap/OpenBao Administrators"})
    # App memberships can change independently when requests are approved or revoked.
    assert groups(record) - tool_paths == (expected if active else set()), row["login"]

admin = user("admin")
with (root / "ad/mounts/contractors.psv").open(encoding="utf-8") as roster:
  for row in csv.DictReader(roster, delimiter="|"):
    record = user(row["login"])
    assert record["enabled"] == (row["status"] == "active"), row["login"]
    assert record["email"] == row["login"] + "@xwf.example.org"
    assert groups(record).isdisjoint(tool_paths | {"/ldap/Employee"}), row["login"]

assert scope_roles("backstage", "realm-management") == {"realm-admin"}
assert {"view-groups", "manage-account"} <= scope_roles("account-console", "account")
roles_path = "/role-mappings/clients/" + clients["realm-management"]["id"]
group = get("group-by-path/ldap/KC%20Realm%20Admin")
assert "realm-admin" in {r["name"] for r in get("groups/" + group["id"] + roles_path)}
assert not get("users/" + admin["id"] + roles_path)
print("World directory profiles, immutable LDAP IDs, memberships, OIDC scopes and signin roles verified")
