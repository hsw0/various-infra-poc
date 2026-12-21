"""Change audit retention in the PoC and verify that YAML reconciliation restores it."""

import json
import os
import subprocess
import uuid

from keycloak_admin import admin_token, root, world_request


def realm(token):
  with world_request(token) as response:
    return json.load(response)


token = admin_token()
baseline = realm(token)
name = "reconcile-test-" + uuid.uuid4().hex
with world_request(token, "/groups", "POST", {"name": name}) as response:
  group = "/groups/" + response.headers["Location"].rsplit("/", 1)[1]
try:
  with world_request(token, method="PUT", data={"eventsExpiration": baseline["eventsExpiration"] + 60}):
    pass
  assert realm(token)["eventsExpiration"] != baseline["eventsExpiration"]
  subprocess.run(
    [os.environ.get("CONTAINER_ENGINE", "./scripts/k8s/engine.py"), "exec", "-T", "keycloak", "bash", "/run/configmaps/keycloak/reconcile.sh"],
    cwd=root,
    check=True,
  )
  token = admin_token()
  actual = realm(token)
  assert actual["id"] == baseline["id"]
  assert actual["eventsExpiration"] == baseline["eventsExpiration"]
  with world_request(token, group) as response:
    assert json.load(response)["name"] == name
finally:
  token = admin_token()
  with world_request(token, method="PUT", data={"eventsExpiration": baseline["eventsExpiration"]}):
    pass
  with world_request(token, group, "DELETE"):
    pass
print("Reconciliation restored audit retention and preserved the local group")
