#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
engine=${CONTAINER_ENGINE:-./scripts/k8s/engine.py}
if [[ -z $("$engine" running grouper-web) ]]; then
  echo 'Wait for ./poc up grouper (or all) to finish, including the scheduled AD identity check.' >&2
  exit 1
fi
members=$("$engine" exec -T ad samba-tool group listmembers 'Pre-Windows 2000 Compatible Access')
if printf '%s\n' "$members" | grep -Fxq 'S-1-5-11'; then
  echo 'Authenticated Users is in the AD compatibility group' >&2
  exit 1
fi
identifiers=$("$engine" exec -T -e "STAFF=$(<ad/mounts/staff.psv)" \
  -e "CONTRACTORS=$(<ad/mounts/contractors.psv)" ad python3 - <<'PY'
import csv
import io
import json
import os
import uuid
import ldb
from samba.auth import system_session
from samba.dcerpc.security import dom_sid
from samba.ndr import ndr_unpack
from samba.param import LoadParm
from samba.samdb import SamDB

config = LoadParm()
config.load_default()
db = SamDB(session_info=system_session(), lp=config)
assert str(db.get_root_basedn()).lower() == "dc=directory,dc=poc,dc=test"
(domain,) = db.search(base=db.domain_dn(), scope=ldb.SCOPE_BASE,
                     attrs=["ms-DS-MachineAccountQuota", "pwdProperties", "minPwdLength"])
assert str(domain["ms-DS-MachineAccountQuota"]) == "0"
assert not int(domain["pwdProperties"][0]) & 1  # DOMAIN_PASSWORD_COMPLEX
assert int(domain["minPwdLength"][0]) == 8
partitions = "CN=Partitions," + str(db.get_config_basedn())
(entry,) = db.search(base=partitions, scope=ldb.SCOPE_BASE, attrs=["uPNSuffixes"])
assert {b"example.org", b"xwf.example.org"} <= set(entry["uPNSuffixes"])
people = {}
for name, suffix in (("STAFF", "example.org"), ("CONTRACTORS", "xwf.example.org")):
  with io.StringIO(os.environ[name]) as roster:
    for row in csv.DictReader(roster, delimiter="|"):
      assert row["login"] not in people
      people[row["login"]] = dict(row, suffix=suffix)
entries = db.search(
  base="OU=Users,OU=World," + str(db.domain_dn()), expression="(objectCategory=person)",
  attrs=["sAMAccountName", "department", "personalTitle", "businessCategory", "manager", "directReports",
         "mail", "userPrincipalName", "employeeID", "userAccountControl", "objectSid", "objectGUID", "mS-DS-ConsistencyGuid"],
)
by_login = {str(entry["sAMAccountName"]): entry for entry in entries}
assert by_login.keys() == people.keys()
employees = set()
for login, row in people.items():
  entry = by_login[login]
  active = row["status"] == "active"
  if active and row["suffix"] == "example.org":
    employees.add(str(entry.dn).encode())
  assert str(entry["userPrincipalName"]) == str(entry["mail"]) == login + "@" + row["suffix"], login
  assert str(entry["employeeID"]) == row["employee_id"], login
  assert bool(int(str(entry["userAccountControl"])) & 2) != active, login
  actual = [str(entry[attr]) for attr in ("department", "personalTitle", "businessCategory")]
  assert actual == [row["department"], row["grade"], row["job_family"]], login
  manager = row["manager"]
  if manager:
    boss = by_login[manager]
    assert str(entry["manager"]) == str(boss.dn), login
    assert str(entry.dn).encode() in boss["directReports"], login
  else:
    assert "manager" not in entry, login
  sid = ndr_unpack(dom_sid, entry["objectSid"][0])
  guid = uuid.UUID(bytes_le=entry["objectGUID"][0])
  consistency_guid = uuid.UUID(bytes_le=entry["mS-DS-ConsistencyGuid"][0])
  print(login, str(entry["mail"]), sid, guid, consistency_guid)
(employee,) = db.search(base=db.domain_dn(), expression="(sAMAccountName=Employee)", attrs=["member"])
assert set(employee["member"]) == employees
groups = db.search(base="OU=Groups,OU=World," + str(db.domain_dn()), scope=ldb.SCOPE_ONELEVEL,
                   expression="(objectClass=group)", attrs=["cn", "mS-DS-ConsistencyGuid"])
print(json.dumps({str(group["cn"]): str(uuid.UUID(bytes_le=group["mS-DS-ConsistencyGuid"][0])) for group in groups}))
PY
)
group_ids=${identifiers##*$'\n'}
identifiers=${identifiers%$'\n'*}
test -n "$identifiers"
echo 'Forest, UPN suffixes, contractor profiles and Employee membership verified'
"$engine" exec -T toolbox /poc/.venv/bin/python - <<'PY' |
import json
from pathlib import Path
from bootstrap.kube import generated
root = Path("/var/lib/poc/credentials")
env = {name: value.decode() for name, value in generated("directory-init", "toolbox").items()}
accounts = dict(line.split() for line in (root / "demo-accounts").read_text().splitlines())
print(json.dumps([accounts["alice@example.org"], env["DOMAIN_ADMIN_PASSWORD"],
                  env["KEYCLOAK_LDAP_PASSWORD"], env["GROUPER_LDAP_PASSWORD"]]))
PY
  "$engine" exec -T ad python3 -c "$(<test/machine-account.py)"
AD_IDENTIFIERS="$identifiers" AD_GROUP_IDS="$group_ids" python3 test/keycloak-directory.py
python3 -c 'import csv, json, sys; json.dump(list(csv.DictReader(sys.stdin, delimiter="|")), sys.stdout)' \
  <ad/mounts/staff.psv | "$engine" exec -T grouper-web sh -c 'cat > /tmp/staff.json'
log=$(mktemp)
trap 'rm -f "$log"' EXIT
gsh=/opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh
"$engine" exec -T -e "AD_IDENTIFIERS=$identifiers" -e "VERIFY_DIRECTORY=$(<test/grouper-directory.gsh)" \
  grouper-web "$gsh" -lightWeightProfile -runarg 'evaluate(System.getenv("VERIFY_DIRECTORY"))' >"$log" 2>&1 || {
  tail -40 "$log" >&2
  exit 1
}
grep -oE 'Verified Grouper directory profiles, organization memberships and wheel privileges$' "$log"
