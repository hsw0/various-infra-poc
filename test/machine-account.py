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
for service, bind_password in (
  ("svc_keycloak", keycloak_password),
  ("svc_grouper", grouper_password),
):
  reader = connect(service + "@directory.poc.test", bind_password)
  people = "OU=Users,OU=World," + str(reader.domain_dn())
  employee = f"CN=Employee,OU=Groups,OU=World,{reader.domain_dn()}"
  common = ["sAMAccountName", "mail", "displayName", "givenName", "sn", "company", "department", "title"]
  (profile,) = reader.search(base=people, expression="(sAMAccountName=minji.kim)",
                             attrs=common + ["memberOf", "businessCategory", "userAccountControl"])
  assert all(profile.get(attr) for attr in common), (service, [attr for attr in common if not profile.get(attr)])
  assert str(profile["mail"]) == "minji.kim@example.org"
  (group,) = reader.search(base=employee, scope=ldb.SCOPE_BASE, attrs=["member"])
  assert str(profile.dn).encode() in group["member"]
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
