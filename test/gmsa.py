"""Run inside the Samba container against a disposable gMSA and reader."""

import os
import secrets
import subprocess

import ldb
from samba.auth import system_session
from samba.dcerpc.security import dom_sid
from samba.domain.models import GroupManagedServiceAccount
from samba.ndr import ndr_unpack
from samba.param import LoadParm
from samba.samdb import SamDB

config = LoadParm()
config.load_default()
db = SamDB(session_info=system_session(), lp=config)
token = secrets.token_hex(5)
reader = "r" + token
password = "Aa1-" + secrets.token_urlsafe(32)
name = "g" + token


def can_read(dn, bind, secret):
  result = subprocess.run(
    [
      "/usr/bin/ldapsearch",
      "-LLL",
      "-x",
      "-H",
      "ldaps://dc.directory.poc.test",
      "-D",
      bind,
      "-y",
      "/dev/stdin",
      "-b",
      str(dn),
      "-s",
      "base",
      "(objectClass=msDS-GroupManagedServiceAccount)",
      "msDS-ManagedPassword",
    ],
    input=secret.encode(),
    stdout=subprocess.PIPE,
    check=True,
    env={
      **os.environ,
      "LDAPTLS_CACERT": "/var/lib/samba/private/tls/ca.pem",
      "LDAPTLS_REQCERT": "demand",
    },
  )
  lines = result.stdout.splitlines()
  assert any(line.startswith(b"dn: ") for line in lines)
  return any(line.startswith(b"msDS-ManagedPassword:: ") for line in lines)


db.newuser(reader, password, userou="OU=Services,OU=World")
try:
  (entry,) = db.search(base=db.domain_dn(), expression=f"(sAMAccountName={reader})", attrs=["objectSid"])
  sid = ndr_unpack(dom_sid, entry["objectSid"][0])
  account = GroupManagedServiceAccount(
    name=name,
    dns_host_name=name + ".directory.poc.test",
    group_msa_membership=f"O:SYG:SYD:(A;;RP;;;{sid})",
  )
  account.save(db)
  try:
    assert can_read(account.dn, str(entry.dn), password), "gMSA reader could not retrieve its password"
    # Use a second disposable user so the DC never needs the PoC roster or passwords.
    other = "u" + token
    other_password = "Aa1-" + secrets.token_urlsafe(32)
    db.newuser(other, other_password, userou="OU=Services,OU=World")
    try:
      assert not can_read(account.dn, other + "@directory.poc.test", other_password), "gMSA reader ACL failed"
    finally:
      db.deleteuser(other)
  finally:
    db.delete(account.dn)
finally:
  db.deleteuser(reader)
print("gMSA password generation and reader ACL verified")
