"""Prepare or remove an isolated OU for the delegated EL10 join test."""

import re
import secrets
import sys

import ldb
from samba.auth import system_session
from samba.dcerpc.security import dom_sid
from samba.ndr import ndr_unpack
from samba.param import LoadParm
from samba.samdb import SamDB
from samba.sd_utils import SDUtils

action, label = sys.argv[1:]
if action not in ("create", "delete") or not re.fullmatch(r"el10[0-9a-f]{8}", label):
  sys.exit("Expected create/delete and an el10 label followed by eight hex digits")
lp = LoadParm()
lp.load_default()
db = SamDB(session_info=system_session(), lp=lp)
ou = "OU=" + label
dn = ou + "," + str(db.domain_dn())
login = "join-" + label
db.transaction_start()
try:
  if action == "create":
    password = "Aa1-" + secrets.token_urlsafe(32)
    db.create_ou(dn)
    db.newuser(login, password, userou=ou)
    (user,) = db.search(base=dn, expression="(sAMAccountName=" + login + ")", attrs=["objectSid"])
    sid = ndr_unpack(dom_sid, user["objectSid"][0])
    computer = "bf967a86-0de6-11d0-a285-00aa003049e2"
    aces = [f"(OA;;CC;{computer};;{sid})"]
    for rights, attribute in (
      ("CR", "00299570-246d-11d0-a768-00aa006e0529"),  # Reset password
      ("WP", "3e0abfd0-126a-11d0-a060-00aa006c33ed"),  # sAMAccountName
      ("WP", "3e978925-8c01-11d0-afda-00c04fd930c9"),  # operatingSystem
      ("WP", "4c164200-20c0-11d0-a768-00aa006e0529"),  # Account restrictions
      ("WP", "20119867-1d04-4ab7-9371-cfc3d5df0afd"),  # Supported encryption types
      ("SW", "72e39547-7b18-11d1-adef-00c04fd8d5cd"),  # Validated DNS hostname
      ("SW", "f3a64788-5306-11d1-a9c5-0000f80367c1"),  # Validated SPN
    ):
      aces.append(f"(OA;CIIO;{rights};{attribute};{computer};{sid})")
    SDUtils(db).update_aces_in_dacl(dn, add_aces=aces)
  else:
    for account in (label + "$", login):
      for entry in db.search(base=dn, scope=ldb.SCOPE_ONELEVEL, expression="(sAMAccountName=" + account + ")"):
        db.delete(entry.dn)
    db.delete(dn)
  db.transaction_commit()
except Exception:
  db.transaction_cancel()
  raise
if action == "create":
  print(password)
