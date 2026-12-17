"""Verify world policies, audit representation and delivery to Mailpit."""

import json
import time
import uuid
from urllib.parse import urlencode

from keycloak_admin import admin_token, opener, world_request

token = admin_token()
with world_request(token) as response:
  realm = json.load(response)
  assert realm["browserFlow"] == "browser-custom"
  assert realm["attributes"]["userProfileEnabled"] == "true"
  assert realm["attributes"]["frontendUrl"] == "https://sso.poc.localhost:8443"
  assert realm["attributes"]["adminEventsExpiration"] == "2592000"
  assert all(
    realm[key]
    for key in (
      "userManagedAccessAllowed",
      "adminPermissionsEnabled",
      "adminEventsEnabled",
      "adminEventsDetailsEnabled",
    )
  )
with world_request(token, "/users/profile") as response:
  profile = json.load(response)
  assert profile["unmanagedAttributePolicy"] == "ADMIN_EDIT"
  attributes = {a["name"]: a for a in profile["attributes"]}
  for name in ("username", "email", "firstName", "lastName", "displayName", "mS-DS-ConsistencyGuid"):
    assert attributes[name]["permissions"]["edit"] == [], name
with world_request(token, "/identity-provider/instances/demo") as response:
  assert json.load(response)["firstBrokerLoginFlowAlias"] == "trusted-idp-first-login"

name = "audit-test-" + uuid.uuid4().hex
record = dict(username=name, enabled=True, attributes={"testAttribute": ["sample"]})
with world_request(token, "/users", "POST", record) as response:
  path = "/users/" + response.headers["Location"].rsplit("/", 1)[1]
try:
  with world_request(token, path) as response:
    local = json.load(response)
    assert local["attributes"]["testAttribute"] == ["sample"]
    assert "mS-DS-ConsistencyGuid" not in local["attributes"]
  query = urlencode(dict(operationTypes="CREATE", resourcePath=path.lstrip("/")))
  with world_request(token, "/admin-events?" + query) as response:
    assert any(json.loads(e["representation"])["username"] == name for e in json.load(response))
finally:
  with world_request(token, path, "DELETE"):
    pass

# Email is read-only in Keycloak. Use an address supplied by AD.
with world_request(token, "/users?exact=true&username=minji.kim") as response:
  (recipient,) = json.load(response)
email = recipient["email"]
assert email == "minji.kim@example.org"


def message_ids():
  query = urlencode(dict(query="to:" + email + " from:keycloak@example.org"))
  with opener.open("https://mail.poc.localhost:8443/api/v1/search?" + query) as response:
    return {m["ID"] for m in json.load(response)["messages"]}


before = message_ids()
with world_request(token, "/users/" + recipient["id"] + "/execute-actions-email", "PUT", ["VERIFY_EMAIL"]):
  pass
for _ in range(20):
  if message_ids() - before:
    break
  time.sleep(0.5)
else:
  raise AssertionError("Keycloak email did not arrive in Mailpit")
print("World policies, audit representation and Mailpit delivery verified")
