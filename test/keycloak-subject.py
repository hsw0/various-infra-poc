"""Evaluate subject mappers in the local world realm, without turning on extra login flows."""

import json
from contextlib import contextmanager
from urllib.parse import urlencode
from uuid import uuid4
from xml.etree import ElementTree

from keycloak_admin import admin_token, world_request

token = admin_token()
label = "subject-test-" + uuid4().hex


def get(path):
  with world_request(token, path) as response:
    return json.load(response)


@contextmanager
def temporary(collection, **fields):
  with world_request(token, collection, "POST", dict(enabled=False, **fields)) as response:
    identifier = response.headers["Location"].rsplit("/", 1)[1]
  try:
    yield identifier
  finally:
    with world_request(token, collection + "/" + identifier, "DELETE"):
      pass


def example(client_id, user_id, kind):
  path = f"/clients/{client_id}/evaluate-scopes/generate-example-{kind}"
  return get(path + "?" + urlencode({"userId": user_id}))


(alice,) = get("/users?username=alice&exact=true")
employee = get("/users/" + alice["id"])
(subject,) = employee["attributes"]["mS-DS-ConsistencyGuid"]
assert employee["attributes"]["LDAP_ID"] == [subject]

# Do not supply either scope list. A new client must inherit its subject from world.
with temporary("/clients", clientId=label, serviceAccountsEnabled=True, fullScopeAllowed=False) as client:
  service = get(f"/clients/{client}/service-account-user")
  with temporary("/users", username=label) as local:
    for user, expected in ((alice["id"], subject), (local, local), (service["id"], service["id"])):
      for kind in ("access-token", "id-token", "userinfo"):
        assert example(client, user, kind)["sub"] == expected, kind

with temporary("/clients", clientId=label + "-light", protocol="openid-connect", fullScopeAllowed=False,
               directAccessGrantsEnabled=False,
               attributes={"client.use.lightweight.access.token.enabled": "true"}) as light:
  access = example(light, alice["id"], "access-token")
  assert access["sub"] == subject and "email" not in access

format_uri = "urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified"
name_id = {
  "name": "mS-DS-ConsistencyGuid", "protocol": "saml", "protocolMapper": "saml-user-attribute-nameid-mapper",
  "config": {"user.attribute": "mS-DS-ConsistencyGuid", "mapper.nameid.format": format_uri},
}
with temporary("/clients", clientId=label + "-saml", protocol="saml", protocolMappers=[name_id],
               baseUrl="https://sso.poc.localhost:8443/", fullScopeAllowed=False,
               attributes={"saml_name_id_format": "username", "saml_force_name_id_format": "true"}) as sp:
  response = ElementTree.fromstring(example(sp, alice["id"], "saml-response"))
  (name,) = response.findall(".//{urn:oasis:names:tc:SAML:2.0:assertion}Subject/{*}NameID")
  assert name.get("Format") == format_uri and name.text == subject
print("Keycloak verified inherited AD, local and service account subjects, lightweight access and SAML NameID")
