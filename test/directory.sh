#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
engine=${CONTAINER_ENGINE:-docker}
members=$("$engine" compose exec -T ad samba-tool group listmembers 'Pre-Windows 2000 Compatible Access')
if printf '%s\n' "$members" | grep -Fxq 'S-1-5-11'; then
  echo 'Authenticated Users is in the AD compatibility group' >&2
  exit 1
fi
"$engine" compose exec -T -e "STAFF=$(<ad/mounts/staff.psv)" -e "CONTRACTORS=$(<ad/mounts/contractors.psv)" ad python3 - <<'PY'
import csv
import io
import os
import ldb
from samba.auth import system_session
from samba.param import LoadParm
from samba.samdb import SamDB

config = LoadParm()
config.load_default()
db = SamDB(session_info=system_session(), lp=config)
assert str(db.get_root_basedn()).lower() == "dc=directory,dc=poc,dc=test"
(domain,) = db.search(base=db.domain_dn(), scope=ldb.SCOPE_BASE, attrs=["ms-DS-MachineAccountQuota"])
assert str(domain["ms-DS-MachineAccountQuota"]) == "0"
partitions = "CN=Partitions," + str(db.get_config_basedn())
(entry,) = db.search(base=partitions, scope=ldb.SCOPE_BASE, attrs=["uPNSuffixes"])
assert {b"example.org", b"xwf.example.org"} <= set(entry["uPNSuffixes"])
with io.StringIO(os.environ["STAFF"]) as roster:
  people = {"alice", "bob", "admin"} | {
    row["login"] for row in csv.DictReader(roster, delimiter="|")
  }
entries = db.search(
  base=db.domain_dn(),
  expression="(userPrincipalName=*@example.org)",
  attrs=["sAMAccountName", "userPrincipalName", "mail"],
)
assert {str(entry["sAMAccountName"]) for entry in entries} == people
for entry in entries:
  assert (
    str(entry["userPrincipalName"])
    == str(entry["mail"])
    == str(entry["sAMAccountName"]) + "@example.org"
  )
(employee,) = db.search(base=db.domain_dn(), expression="(sAMAccountName=Employee)", attrs=["member"])
assert set(employee["member"]) == {str(entry.dn).encode() for entry in entries}
with io.StringIO(os.environ["CONTRACTORS"]) as roster:
  contractors = {row["login"] + "@xwf.example.org" for row in csv.DictReader(roster, delimiter="|")}
entries = db.search(
  base=db.domain_dn(), expression="(userPrincipalName=*@xwf.example.org)", attrs=["userPrincipalName", "mail"]
)
assert {str(entry["userPrincipalName"]) for entry in entries} == contractors
assert all(str(entry["userPrincipalName"]) == str(entry["mail"]) for entry in entries)
entries = db.search(
  base="OU=Users,OU=World," + str(db.domain_dn()), expression="(objectCategory=person)",
  attrs=["sAMAccountName", "department", "personalTitle", "businessCategory", "manager", "directReports"],
)
by_login = {str(entry["sAMAccountName"]): entry for entry in entries}
assert set(by_login) == people | {email.split("@")[0] for email in contractors}
def check_profile(login, department, grade, family, manager):
  entry = by_login[login]
  actual = [str(entry[attr]) for attr in ("department", "personalTitle", "businessCategory")]
  assert actual == [department, grade, family], login
  if manager:
    boss = by_login[manager]
    assert str(entry["manager"]) == str(boss.dn), login
    assert str(entry.dn).encode() in boss["directReports"], login
  else:
    assert "manager" not in entry, login
for name in ("STAFF", "CONTRACTORS"):
  with io.StringIO(os.environ[name]) as roster:
    for row in csv.DictReader(roster, delimiter="|"):
      check_profile(row["login"], row["department"], row["grade"], row["job_family"], row["manager"])
check_profile("alice", "Engineering", "대리", "개발자", "jae.park")
check_profile("admin", "Engineering", "책임", "정보 보안", "bob")
check_profile("bob", "Operations", "본부장", "경영", "")
print("Forest, UPN suffixes, contractor profiles and Employee membership verified")
PY
"$engine" compose exec -T toolbox /poc/.venv/bin/python - <<'PY' |
import json
from pathlib import Path
root = Path("/var/lib/poc/credentials")
env = dict(line.split("=", 1) for line in (root / "ad.env").read_text().splitlines())
accounts = dict(line.split() for line in (root / "demo-accounts").read_text().splitlines())
print(json.dumps([accounts["alice@example.org"], env["DOMAIN_ADMIN_PASSWORD"],
                  (root / "keycloak-ldap").read_text(), env["GROUPER_LDAP_PASSWORD"]]))
PY
  "$engine" compose exec -T ad python3 -c "$(<test/machine-account.py)"
python3 test/keycloak-directory.py
"$engine" compose exec -T grouper-web sh -c 'cat > /tmp/staff.psv' <ad/mounts/staff.psv
"$engine" compose exec -T grouper-web sh -c 'cat > /tmp/verify-directory.gsh' <test/grouper-directory.gsh
log=$(mktemp)
trap 'rm -f "$log"' EXIT
gsh=/opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh
"$engine" compose exec -T grouper-web "$gsh" /tmp/verify-directory.gsh >"$log" 2>&1 || {
  tail -40 "$log" >&2
  exit 1
}
grep -Fx 'Verified Grouper directory profiles, organization memberships and wheel privileges' "$log"
