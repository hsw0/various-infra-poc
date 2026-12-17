import json
import sys
import uuid

import ldb
from samba.credentials import Credentials
from samba.param import LoadParm
from samba.samdb import SamDB

config = LoadParm()
config.load_default()
config.set("tls cafile", "/var/lib/samba/private/tls/ca.pem")
config.set("tls verify peer", "ca_and_name")


def connect(email, password):
  credentials = Credentials()
  credentials.guess(config)
  credentials.set_bind_dn(email)
  credentials.set_password(password)
  return SamDB(url="ldaps://dc.directory.poc.test", credentials=credentials, lp=config)


password, admin_password, keycloak_password, grouper_password = json.load(sys.stdin)
alice = connect("alice@example.org", password)
admin = connect("admin@example.org", admin_password)
settings = "CN=Directory Service,CN=Windows NT,CN=Services," + str(admin.get_config_basedn())
(entry,) = admin.search(base=settings, scope=ldb.SCOPE_BASE, attrs=["dSHeuristics"])
flags = str(entry["dSHeuristics"])
assert flags[2] == "1" and flags[27:29] == "11"
services = "OU=Services,OU=World," + str(admin.domain_dn())
query = "(|(sAMAccountName=svc_keycloak)(sAMAccountName=svc_grouper))"
assert len(admin.search(base=services, scope=ldb.SCOPE_ONELEVEL, expression=query)) == 2
assert not alice.search(base=services, scope=ldb.SCOPE_ONELEVEL, expression=query)
assert not alice.search(base=alice.domain_dn(), scope=ldb.SCOPE_SUBTREE, expression=query, attrs=["dn"])
print("Service accounts visible to the domain admin and hidden from Alice in LDAP searches")
fields = ["displayName", "mail", "objectSid", "objectGUID"]
(coworker,) = alice.search(base=alice.domain_dn(), expression="(sAMAccountName=bob)",
                          attrs=fields + ["allowedAttributesEffective"])
(expected,) = admin.search(base=coworker.dn, scope=ldb.SCOPE_BASE, attrs=fields)
assert all(coworker.get(attr) and list(coworker[attr]) == list(expected[attr]) for attr in fields)
assert b"mS-DS-ConsistencyGuid" not in coworker.get("allowedAttributesEffective", [])
print("Alice can read Bob's display name, email, SID and GUID in AD")
identifiers = ["objectGUID", "mS-DS-ConsistencyGuid"]
attributes = identifiers + ["allowedAttributesEffective"]
for service, bind_password in (
  ("svc_keycloak", keycloak_password),
  ("svc_grouper", grouper_password),
):
  reader = connect(service + "@directory.poc.test", bind_password)
  people = "OU=Users,OU=World," + str(reader.domain_dn())
  employee = f"CN=Employee,OU=Groups,OU=World,{reader.domain_dn()}"
  common = ["sAMAccountName", "mail", "displayName", "givenName", "sn", "company", "department", "title"]
  (profile,) = reader.search(base=people, expression="(sAMAccountName=minji.kim)",
                             attrs=common + ["memberOf", "businessCategory", "userAccountControl"] + attributes)
  assert all(profile.get(attr) for attr in common), (service, [attr for attr in common if not profile.get(attr)])
  assert str(profile["mail"]) == "minji.kim@example.org"
  (group,) = reader.search(base=employee, scope=ldb.SCOPE_BASE, attrs=["member"] + attributes)
  assert str(profile.dn).encode() in group["member"]
  # The DC reports effective write permissions without modifying either identifier.
  expected_writes = {b"mS-DS-ConsistencyGuid"} if service == "svc_grouper" else set()
  for entry in (profile, group):
    for attr in identifiers:
      assert entry.get(attr) and len(entry[attr][0]) == 16, (service, entry.dn, attr)
    writable = set(entry.get("allowedAttributesEffective", []))
    assert writable == expected_writes, (service, entry.dn, writable)
  # ad.sh removes the broad compatibility grant. Only Grouper needs these two user properties.
  if service == "svc_grouper":
    assert employee.encode() in profile["memberOf"]
    assert profile.get("businessCategory")
  else:
    (state,) = admin.search(base=profile.dn, scope=ldb.SCOPE_BASE, attrs=["userAccountControl"])
    assert list(profile["userAccountControl"]) == list(state["userAccountControl"])
    assert "memberOf" not in profile and "businessCategory" not in profile
print("Keycloak can read the AD account-disabled flag")
print("Both services read staff profiles and group members. Only Grouper reads memberOf and businessCategory.")
print("Both services read the user and group GUIDs. Only Grouper can write mS-DS-ConsistencyGuid.")
name = "QT" + uuid.uuid4().hex[:10]
dn = "CN=" + name + ",CN=Computers," + str(admin.domain_dn())
computer = {"dn": dn, "objectClass": "computer", "sAMAccountName": name + "$", "userAccountControl": "4098"}
try:
  alice.add(computer)
except ldb.LdbError as error:
  if error.args[0] != ldb.ERR_INSUFFICIENT_ACCESS_RIGHTS:
    raise
else:
  admin.delete(dn)
  raise AssertionError("Alice created a computer in CN=Computers")
admin.add(computer)
admin.delete(dn)
print("Computer creation denied for Alice and allowed for the domain admin")
