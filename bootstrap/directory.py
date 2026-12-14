"""Provision the PoC directory over verified LDAPS after the DC is ready."""
import csv
from fcntl import LOCK_EX, flock
import json
import os
from pathlib import Path
import ssl

from ldap3 import Connection, MODIFY_ADD, MODIFY_DELETE, MODIFY_REPLACE, NONE, LEVEL, Server, Tls
from ldap3.utils.conv import escape_filter_chars
from ldap3.utils.dn import escape_rdn

BASE = "DC=directory,DC=poc,DC=test"
PEOPLE = "OU=Users,OU=World," + BASE
GROUPS = "OU=Groups,OU=World," + BASE
SERVICES = "OU=Services,OU=World," + BASE
SECRETS = Path("/var/lib/poc/credentials")


def roster():
    yield dict(login="alice", department="Engineering", grade="대리", job_family="개발자", manager="jae.park")
    yield dict(login="bob", department="Operations", grade="본부장", job_family="경영", manager="")
    yield dict(login="admin", department="Engineering", grade="책임", job_family="정보 보안", manager="bob")
    for name, suffix in (("staff", "example.org"), ("contractors", "xwf.example.org")):
        with Path(f"/opt/poc/ad/{name}.psv").open(encoding="utf-8") as data:
            for row in csv.DictReader(data, delimiter="|"):
                yield dict(row, suffix=suffix)


def find(db, parent, name):
    db.search(parent, f"(sAMAccountName={escape_filter_chars(name)})", LEVEL,
              attributes=["member", "objectGUID"])
    return db.entries[0] if db.entries else None


def user(db, parent, login, password, attributes):
    entry = find(db, parent, login)
    if entry:
        db.modify(entry.entry_dn, {key: [(MODIFY_REPLACE, [value])] for key, value in attributes.items()})
        return entry.entry_dn
    dn = f"CN={escape_rdn(login)},{parent}"
    # Set the password only when creating a user. A rerun must not reset it.
    db.add(dn, "user", dict(attributes, sAMAccountName=login,
                            unicodePwd=f'"{password}"'.encode("utf-16-le"), userAccountControl=512))
    return dn


def group(db, name, desired, *, parent=GROUPS, replace=False):
    entry = find(db, parent, name)
    if not entry:
        if parent != GROUPS:
            raise RuntimeError(f"Built-in group missing: {name}")
        db.add(f"CN={escape_rdn(name)},{parent}", "group",
               dict(sAMAccountName=name, member=sorted(desired)))
        return
    current = set(entry.member.values)
    if replace and current != desired:
        db.modify(entry.entry_dn, {"member": [(MODIFY_REPLACE, sorted(desired))]})
    elif desired - current:
        db.modify(entry.entry_dn, {"member": [(MODIFY_ADD, sorted(desired - current))]})


def save_team_memberships(path, memberships):
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(memberships, sort_keys=True) + "\n")
    pending.replace(path)


def reconcile_teams(db, teams, state_path):
    first_run = not state_path.exists()
    previous = {} if first_run else json.loads(state_path.read_text())
    pending = {}
    updated = {}
    changes = {}
    for name in sorted(teams.keys() | previous.keys()):
        entry = find(db, GROUPS, name)
        if entry is None:
            if name not in teams:
                continue
            db.add(f"CN={escape_rdn(name)},{GROUPS}", "group", {"sAMAccountName": name})
            entry = find(db, GROUPS, name)

        # The GUID distinguishes a group from a replacement with the same name.
        guid = entry.objectGUID.raw_values[0].hex()
        current = set(entry.member.values)
        desired = teams.get(name, set())
        before = previous.get(name, {})
        if first_run:
            owned = current & desired
        else:
            owned = set(before["members"]) if before.get("guid") == guid else set()
        add = desired - current
        remove = (owned - desired) & current
        operations = []
        if add:
            operations.append((MODIFY_ADD, sorted(add)))
        if remove:
            operations.append((MODIFY_DELETE, sorted(remove)))
        if operations:
            changes[entry.entry_dn] = operations

        claimed = owned | add
        if claimed:
            pending[name] = {"guid": guid, "members": sorted(claimed)}
        if claimed & desired:
            updated[name] = {"guid": guid, "members": sorted(claimed & desired)}

    # Record additions before applying them and keep removals recorded until they succeed.
    if first_run or pending != previous:
        save_team_memberships(state_path, pending)
    for dn, operations in changes.items():
        db.modify(dn, {"member": operations})
    if updated != pending:
        save_team_memberships(state_path, updated)


def seed(db, credentials):
    user(db, SERVICES, "svc_grouper", credentials["GROUPER_LDAP_PASSWORD"],
         {"userPrincipalName": "svc_grouper@directory.poc.test"})
    user(db, SERVICES, "svc_keycloak", (SECRETS / "keycloak-ldap").read_text(),
         {"userPrincipalName": "svc_keycloak@directory.poc.test",
          "servicePrincipalName": "keycloak/dc.directory.poc.test", "msDS-SupportedEncryptionTypes": 24})
    passwords = dict(line.split() for line in (SECRETS / "demo-accounts").read_text().splitlines())
    passwords["admin@example.org"] = credentials["DOMAIN_ADMIN_PASSWORD"]
    people = list(roster())
    dns = {}
    teams = {}
    for person in people:
        login = person["login"]
        email = login + "@" + person.get("suffix", "example.org")
        tenant = "data" if person["department"] == "Data" else login.replace(".", "-")
        attributes = dict(mail=email, userPrincipalName=email, givenName=person.get("given", login),
                          sn=person.get("family", "Demo"), displayName=person.get("display", login),
                          department=person["department"], personalTitle=person["grade"],
                          businessCategory=person["job_family"], company="tenant-" + tenant)
        if "title" in person:
            attributes["title"] = person["title"]
        dns[login] = user(db, PEOPLE, login, passwords[email], attributes)
        if "team" in person:
            for level in ("division", "department", "team"):
                teams.setdefault(level + "-" + person[level], set()).add(dns[login])

    # Resolve references only after all managers exist.
    for person in people:
        manager = person["manager"]
        values = [dns[manager]] if manager else []
        db.modify(dns[person["login"]], {"manager": [(MODIFY_REPLACE, values)]})
    reconcile_teams(db, teams, SECRETS.parent / "directory-memberships.json")
    db.search(PEOPLE, "(&(objectClass=user)(userPrincipalName=*@example.org))", LEVEL)
    group(db, "Employee", {entry.entry_dn for entry in db.entries}, replace=True)
    for name in ("KC Realm Admin", "Grouper Admin"):
        group(db, name, {dns["admin"]})
    for name in ("Domain Admins", "Enterprise Admins"):
        group(db, name, {dns["admin"]}, parent="CN=Users," + BASE)
    print(f"Provisioned {len(dns)} people and {len(teams)} organization groups")


if __name__ == "__main__":
    os.umask(0o077)
    settings = dict(line.split("=", 1) for line in (SECRETS / "ad.env").read_text().splitlines())
    # Samba's DC certificate lacks an authority key identifier. Use the TLS
    # client context with ldap3's mandatory chain and hostname verification.
    tls = Tls(version=ssl.PROTOCOL_TLS_CLIENT, validate=ssl.CERT_REQUIRED,
              ca_certs_file="/poc-volumes/trust/ad-ca.pem")
    server = Server("dc.directory.poc.test", use_ssl=True, tls=tls, get_info=NONE, connect_timeout=10)
    with (SECRETS.parent / "init.lock").open("a") as lock:
        flock(lock, LOCK_EX)
        with Connection(server, "Administrator@directory.poc.test", settings["ADMINPASS"], auto_bind=True,
                        raise_exceptions=True, auto_referrals=False, check_names=False) as directory:
            seed(directory, settings)
