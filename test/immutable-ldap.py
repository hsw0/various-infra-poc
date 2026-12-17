"""Toolbox side of immutable-directory.py. Remove the pair when the caller closes stdin."""

from contextlib import ExitStack
import json
import re
import ssl
import sys

from ldap3 import BASE, MODIFY_REPLACE, NONE, Connection, Server, Tls

from bootstrap.directory import ACCOUNT_DISABLED, GROUPS, NORMAL_ACCOUNT, PEOPLE, SECRETS

label, = sys.argv[1:]
base = "OU=World,DC=directory,DC=poc,DC=test"
if not re.fullmatch(r"guid[0-9a-f]{12}", label) or (PEOPLE, GROUPS) != ("OU=Users," + base, "OU=Groups," + base):
    sys.exit("Expected a temporary account in the demo directory")

settings = dict(line.split("=", 1) for line in (SECRETS / "ad.env").read_text().splitlines())
tls = Tls(version=ssl.PROTOCOL_TLS_CLIENT, validate=ssl.CERT_REQUIRED, ca_certs_file="/poc-volumes/trust/ad-ca.pem")
server = Server("dc.directory.poc.test", use_ssl=True, tls=tls, get_info=NONE, connect_timeout=10)
dns = {"user": f"CN={label},{PEOPLE}", "group": f"CN=g{label},{GROUPS}"}
original = {}


def identifiers(kind):
    db.search(dns[kind], "(objectClass=*)", BASE, attributes=["objectGUID", "mS-DS-ConsistencyGuid", "description"])
    (record,) = db.entries
    (guid,) = record.objectGUID.raw_values
    if record.description.raw_values != [label.encode()] or guid != original.setdefault(kind, guid):
        raise RuntimeError("Temporary object was replaced")
    return [value.hex() for value in [guid, *record["mS-DS-ConsistencyGuid"].raw_values]]


def remove(kind):
    identifiers(kind)  # Verify ownership again before deleting the current DN.
    db.delete(dns[kind])


with Connection(server, "Administrator@directory.poc.test", settings["ADMINPASS"], auto_bind=True,
                raise_exceptions=True, auto_referrals=False, check_names=False) as db, ExitStack() as cleanup:
    # No password, no login and no application role. The only membership is a temporary distribution group.
    email = label + "@xwf.example.org"
    db.add(dns["user"], "user", dict(sAMAccountName=label, description=label, givenName="Directory", sn="Test",
                                     displayName="Directory Test", userPrincipalName=email, mail=email,
                                     userAccountControl=NORMAL_ACCOUNT | ACCOUNT_DISABLED))
    cleanup.callback(remove, "user")
    db.add(dns["group"], "group", dict(sAMAccountName="g" + label, description=label, groupType=2, member=[dns["user"]]))
    cleanup.callback(remove, "group")

    for command in sys.stdin:
        if command.strip() == "rename":
            for kind, name in (("user", "r" + label), ("group", "rg" + label)):
                identifiers(kind)
                db.modify_dn(dns[kind], "CN=" + name)
                dns[kind] = "CN=" + name + "," + dns[kind].split(",", 1)[1]
                db.modify(dns[kind], {"sAMAccountName": [(MODIFY_REPLACE, [name])]})
        elif command.strip() != "read":
            raise ValueError("Unknown directory test operation")
        print(json.dumps({kind: identifiers(kind) for kind in dns}), flush=True)
