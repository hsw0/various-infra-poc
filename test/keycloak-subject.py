"""Evaluate subject and name mappers in world without enabling extra login flows."""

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
def temporary_client(**fields):
  with world_request(token, "/clients", "POST", dict(enabled=False, fullScopeAllowed=False, **fields)) as response:
    identifier = response.headers["Location"].rsplit("/", 1)[1]
  try:
    yield identifier
  finally:
    with world_request(token, "/clients/" + identifier, "DELETE"):
      pass


@contextmanager
def local_user():
  # The world profile makes both name fields read-only in the user editor.
  user = dict(username=label, enabled=False, firstName="Local", lastName="Example")
  with world_request(token, "/partialImport", "POST", dict(ifResourceExists="FAIL", users=[user])) as response:
    (result,) = json.load(response)["results"]
  assert result["action"] == "ADDED" and result["resourceName"] == label
  try:
    yield result["id"]
  finally:
    with world_request(token, "/users/" + result["id"], "DELETE"):
      pass


def example(client_id, user_id, kind):
  path = f"/clients/{client_id}/evaluate-scopes/generate-example-{kind}"
  return get(path + "?" + urlencode({"userId": user_id}))


def employee(login):
  (record,) = get("/users?username=" + login + "&exact=true")
  user = get("/users/" + record["id"])
  attributes = user["attributes"]
  (subject,) = attributes["mS-DS-ConsistencyGuid"]
  assert attributes["LDAP_ID"] == [subject]
  (display,) = attributes["displayName"]
  assert display and display != user["firstName"] + " " + user["lastName"], login
  return user["id"], subject, display


def check_claims(client, user, subject, name):
  for kind in ("access-token", "id-token", "userinfo"):
    claims = example(client, user, kind)
    assert claims["sub"] == subject, kind
    assert "ad_display_name" not in claims, kind
    if name is not None:
      assert claims["name"] == name, kind


alice = employee("alice")
minji = employee("minji.kim")

# Omit both scope lists so the new client inherits the realm's subject and profile mappers.
with temporary_client(clientId=label, serviceAccountsEnabled=True) as client:
  check_claims(client, *alice)
  check_claims(client, *minji)
  service = get(f"/clients/{client}/service-account-user")
  check_claims(client, service["id"], service["id"], None)
  with local_user() as local:
    check_claims(client, local, local, "Local Example")

# Check the former client-specific mapper is also absent from the deployed Backstage client.
(backstage,) = get("/clients?clientId=backstage")
check_claims(backstage["id"], *minji)

user_id, subject, _ = alice
with temporary_client(clientId=label + "-no-profile", defaultClientScopes=["basic", "subject-from-ConsistencyGuid"],
                      optionalClientScopes=[]) as minimal:
  for kind in ("access-token", "id-token", "userinfo"):
    claims = example(minimal, user_id, kind)
    assert claims["sub"] == subject, kind
    assert {"name", "given_name", "family_name", "ad_display_name"}.isdisjoint(claims), kind

with temporary_client(clientId=label + "-light", protocol="openid-connect", directAccessGrantsEnabled=False,
                      attributes={"client.use.lightweight.access.token.enabled": "true"}) as light:
  access = example(light, user_id, "access-token")
  assert access["sub"] == subject and {"email", "name", "ad_display_name"}.isdisjoint(access)

format_uri = "urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified"
name_id = {
  "name": "mS-DS-ConsistencyGuid", "protocol": "saml", "protocolMapper": "saml-user-attribute-nameid-mapper",
  "config": {"user.attribute": "mS-DS-ConsistencyGuid", "mapper.nameid.format": format_uri},
}
with temporary_client(clientId=label + "-saml", protocol="saml", protocolMappers=[name_id],
                      baseUrl="https://sso.poc.localhost:8443/",
                      attributes={"saml_name_id_format": "username", "saml_force_name_id_format": "true"}) as sp:
  response = ElementTree.fromstring(example(sp, user_id, "saml-response"))
  (name,) = response.findall(".//{urn:oasis:names:tc:SAML:2.0:assertion}Subject/{*}NameID")
  assert name.get("Format") == format_uri and name.text == subject
print("Keycloak verified AD, local and service account subjects, profile names, lightweight access and SAML NameID")
