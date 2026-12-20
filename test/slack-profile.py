"""Observe a scheduled Slack profile update and its reversal on the local demo stack."""

from base64 import b64encode
from importlib import import_module
import json
import os
import secrets
import subprocess
import time

scim = import_module("scim-org")
login = "yuna.seo"


def change_profile(old, new):
  # Change both fields atomically, refusing concurrent edits or an unexpected initial profile.
  lines = [f"dn: CN={login},OU=Users,OU=World,DC=directory,DC=poc,DC=test", "changetype: modify"]
  for field in old:
    for operation, values in (("delete", old), ("add", new)):
      value = b64encode(values[field].encode()).decode()
      lines.extend((f"{operation}: {field}", f"{field}:: {value}", "-"))
  engine = os.getenv("CONTAINER_ENGINE", "./scripts/k8s/engine.py")
  subprocess.run(
    [engine, "exec", "-T", "ad", "ldbmodify", "-H", "/var/lib/samba/private/sam.ldb"],
    cwd=scim.root, input="\n".join(lines) + "\n\n", text=True, capture_output=True, check=True,
  )


def await_profile(slack, expected, identity=None):
  deadline = time.monotonic() + 420
  while time.monotonic() < deadline:
    users = scim.page(slack, "Users", filter=f'userName eq "{login}"').get("Resources")
    if users:
      assert len(users) == 1 and users[0]["active"], "Expected one active Slack profile"
      user = users[0]
      assert user["userName"] == login, "SCIM userName should follow sAMAccountName"
      current = (user["id"], user["externalId"])
      assert all(current) and current[0] != current[1], "Missing or confused target and source IDs"
      assert identity is None or current == identity, "Profile update replaced the Slack identity"
      department = user.get(scim.enterprise_schema, {}).get("department")
      if user.get("title") == expected["title"] and department == expected["department"]:
        return current
    time.sleep(5)
  raise TimeoutError("Scheduled Slack profile sync did not converge")


def main():
  original = {key: scim.staff()[login][key] for key in ("title", "department")}
  directories = json.loads(scim.runtime("permissions"))["directories"]
  slack = scim.connect(next(item for item in directories.values() if item["service"] == "slack"))
  identity = await_profile(slack, original)
  suffix = secrets.token_hex(5)
  temporary = {key: value + " " + suffix for key, value in original.items()}
  change_profile(original, temporary)
  try:
    await_profile(slack, temporary, identity)
    print("Slack title and department updates preserved the SCIM and Grouper member IDs", flush=True)
  finally:
    change_profile(temporary, original)
    await_profile(slack, original, identity)
  print("AD and Slack profile restored")


if __name__ == "__main__":
  main()
