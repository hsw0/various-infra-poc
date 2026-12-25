"""Provision the PoC directory over verified LDAPS after the DC is ready."""
from fcntl import LOCK_EX, flock
import json
import os
import ssl

from ldap3 import Connection, MODIFY_ADD, MODIFY_DELETE, MODIFY_REPLACE, NONE, LEVEL, Server, Tls
from ldap3.utils.conv import escape_bytes, escape_filter_chars
from ldap3.utils.dn import escape_rdn

from .roster import LEVELS, SOURCE, STAFF, STATE, current_catalog, identity_records, publish, validate_catalog

BASE = "DC=directory,DC=poc,DC=test"
PEOPLE = "OU=Users,OU=World," + BASE
GROUPS = "OU=Groups,OU=World," + BASE
SERVICES = "OU=Services,OU=World," + BASE
SECRETS = STATE / "credentials"
ACCOUNT_DISABLED = 2
NORMAL_ACCOUNT = 512


def find(db, parent, name):
    db.search(parent, f"(sAMAccountName={escape_filter_chars(name)})", LEVEL,
              attributes=["member", "objectGUID"])
    return db.entries[0] if db.entries else None


def member_dns(entry):
    # With schema lookup disabled ldap3 may render values as Python byte literals.
    return {raw.decode("utf-8") for raw in entry.member.raw_values}


def user(db, parent, login, password, attributes):
    entry = find(db, parent, login)
    if entry:
        db.modify(entry.entry_dn, {key: [(MODIFY_REPLACE, [value])] for key, value in attributes.items()})
        return entry.entry_dn
    dn = f"CN={escape_rdn(login)},{parent}"
    # Set the password only when creating a user. A rerun must not reset it.
    db.add(dn, "user", {"sAMAccountName": login, "unicodePwd": f'"{password}"'.encode("utf-16-le"),
                        "userAccountControl": NORMAL_ACCOUNT, **attributes})
    return dn


def create_group(db, name, members=None):
    attributes = {"sAMAccountName": name}
    if members:
        attributes["member"] = sorted(members)
    db.add(f"CN={escape_rdn(name)},{GROUPS}", "group", attributes)


def group(db, name, desired, *, parent=GROUPS, replace=False, remove=False):
    entry = find(db, parent, name)
    if not entry:
        if parent != GROUPS:
            raise RuntimeError(f"Built-in group missing: {name}")
        create_group(db, name, None if remove else desired)
        return
    current = member_dns(entry)
    if remove:
        if desired & current:
            db.modify(entry.entry_dn, {"member": [(MODIFY_DELETE, sorted(desired & current))]})
    elif replace and current != desired:
        db.modify(entry.entry_dn, {"member": [(MODIFY_REPLACE, sorted(desired))]})
    elif desired - current:
        db.modify(entry.entry_dn, {"member": [(MODIFY_ADD, sorted(desired - current))]})


def save_history(path, records):
    publish(path, json.dumps(records, sort_keys=True) + "\n")


def reconcile_teams(db, teams, user_dns, state_path):
    # AD updates member DNs when an account is renamed. Keep ownership by objectGUID.
    user_ids = {dn.casefold(): guid for guid, dn in user_dns.items()}
    first_run = not state_path.exists()
    previous = {} if first_run else json.loads(state_path.read_text())
    groups = {}
    for name, desired in sorted(teams.items()):
        entry = find(db, GROUPS, name)
        if entry is None:
            create_group(db, name)
            entry = find(db, GROUPS, name)
        groups[entry.objectGUID.raw_values[0].hex()] = entry, desired

    # A team can be renamed or disappear from the roster. Never remove members
    # from a new group just because it has the old name.
    for guid in sorted(previous.keys() - groups.keys()):
        key = escape_bytes(bytes.fromhex(guid))
        db.search(GROUPS, f"(&(objectClass=group)(objectGUID={key}))", LEVEL, attributes=["member"])
        if db.entries:
            groups[guid] = db.entries[0], set()

    pending = {}
    updated = {}
    changes = {}
    for guid, (entry, desired) in groups.items():
        current = {user_id: dn for dn in member_dns(entry) if (user_id := user_ids.get(dn.casefold()))}
        owned = current.keys() & desired if first_run else set(previous.get(guid, ()))
        add = desired - current.keys()
        remove = (owned - desired) & current.keys()
        operations = []
        if add:
            operations.append((MODIFY_ADD, sorted(user_dns[user_id] for user_id in add)))
        if remove:
            operations.append((MODIFY_DELETE, sorted(current[user_id] for user_id in remove)))
        if operations:
            changes[entry.entry_dn] = operations

        claimed = owned | add
        if claimed:
            pending[guid] = sorted(claimed)
        if claimed & desired:
            updated[guid] = sorted(claimed & desired)

    # Record additions before applying them and keep removals recorded until they succeed.
    if first_run or pending != previous:
        save_history(state_path, pending)
    for dn, operations in changes.items():
        db.modify(dn, {"member": operations})
    if updated != pending:
        save_history(state_path, updated)


def existing_accounts(db):
    # Read the entire OU before making changes, including on a restart past AD's page limit.
    entries = db.extend.standard.paged_search(
        PEOPLE, "(objectClass=user)", LEVEL, paged_size=500, paged_criticality=True,
        attributes=["sAMAccountName", "objectGUID", "employeeID", "userAccountControl"])
    accounts = {}
    for entry in entries:
        if entry["type"] != "searchResEntry":
            continue
        values = entry["raw_attributes"]
        login = values["sAMAccountName"][0].decode().lower()
        accounts[login] = {
            "dn": entry["dn"],
            "guid": values["objectGUID"][0].hex(),
            "employee_id": values["employeeID"][0].decode() if values.get("employeeID") else None,
            "control": int(values["userAccountControl"][0]),
        }
    return accounts


def account_controls(people, accounts, previous):
    """Preflight the whole OU before any writes, including service account updates."""
    retired = previous.keys() - people.keys()
    if retired:
        raise ValueError(f"Missing previously managed AD accounts in roster: {sorted(retired)}")
    ids = {row["employee_id"]: login for login, row in people.items()}
    for login, account in accounts.items():
        if ids.get(account["employee_id"], login) != login:
            raise ValueError(f"{login}: employee ID already assigned to another AD login")
    controls = {}
    for login, row in people.items():
        account = accounts.get(login)
        old = previous.get(login)
        if old and (not account or account["guid"] != old["guid"]):
            raise ValueError(f"{login}: managed AD account missing or replaced")
        if account and account["employee_id"] != row["employee_id"]:
            raise ValueError(f"{login}: AD employeeID does not match the roster")
        control = account["control"] if account else NORMAL_ACCOUNT
        if row["status"] != "active":
            control |= ACCOUNT_DISABLED
        elif control & ACCOUNT_DISABLED:
            if not old or old["status"] != "leave" or old.get("resume_on_return") is not True:
                raise ValueError(f"{login}: AD account disabled outside the roster, review before enabling")
            control &= ~ACCOUNT_DISABLED
        controls[login] = control
    return controls


def missing_application_groups(db, catalog, state, returning):
    """Check pending app removals before enabling anyone, including during a policy change."""
    def groups(data):
        return {rule["directoryGroup"] for rule in data["requests"].values() if "directoryGroup" in rule}

    desired = groups(catalog)
    names = desired
    if returning and (state / "kube/candidate/permissions.json").exists():
        names = desired | groups(json.loads((state / "kube/permissions.json").read_bytes()))
    if not names:
        return []
    matches = "".join(f"(sAMAccountName={escape_filter_chars(name)})" for name in sorted(names))
    attributes = ["sAMAccountName", "member"] if returning else ["sAMAccountName"]
    db.search(GROUPS, f"(&(objectClass=group)(|{matches}))", LEVEL, attributes=attributes)
    found = set()
    for entry in db.entries:
        name = entry.sAMAccountName.raw_values[0].decode()
        found.add(name.casefold())
        if returning:
            for dn in member_dns(entry):
                login = returning.get(dn.casefold())
                if login:
                    raise ValueError(f"{login}: AD group {name} still grants access. Reapply leave with Grouper "
                                     "and confirm removal before returning to active.")
    return sorted(name for name in desired if name.casefold() not in found)


def seed(db, credentials, *, source=SOURCE, state=STATE):
    catalog = current_catalog(state)
    people = validate_catalog(catalog, source=source, state=state)
    if identity_records(people) != json.loads((state / "kube/roster.json").read_bytes()):
        raise ValueError("Roster changed since poc-init. Run initialization again.")
    history = state / "directory-accounts.json"
    previous = json.loads(history.read_bytes()) if history.exists() else {}
    accounts = existing_accounts(db)
    controls = account_controls(people, accounts, previous)
    returning = {accounts[login]["dn"].casefold(): login for login, old in previous.items()
                 if old["status"] == "leave" and people[login]["status"] == "active"}
    new_groups = missing_application_groups(db, catalog, state, returning)
    root = state / "credentials"
    password = (root / "demo-password").read_text()
    user(db, SERVICES, "svc_grouper", credentials["GROUPER_LDAP_PASSWORD"],
         {"userPrincipalName": "svc_grouper@directory.poc.test"})
    user(db, SERVICES, "svc_keycloak", (root / "keycloak-ldap").read_text(),
         {"userPrincipalName": "svc_keycloak@directory.poc.test",
          "servicePrincipalName": "HTTP/sso.poc.localhost", "msDS-SupportedEncryptionTypes": 24})
    dns = {}
    teams = {}
    employees = set()
    applied = previous.copy()
    for login, person in people.items():
        email = login + "@" + person["suffix"]
        tenant = "data" if person["department"] == "Data" else login.replace(".", "-")
        attributes = dict(mail=email, userPrincipalName=email, givenName=person["given"],
                          sn=person["family"], displayName=person["display"], title=person["title"],
                          employeeID=person["employee_id"],
                          department=person["department"], personalTitle=person["grade"],
                          businessCategory=person["job_family"], company="tenant-" + tenant)
        if login not in accounts or controls[login] != accounts[login]["control"]:
            attributes["userAccountControl"] = controls[login]
        initial = credentials["DOMAIN_ADMIN_PASSWORD"] if login == "admin" else password
        dns[login] = user(db, PEOPLE, login, initial, attributes)
        guid = accounts[login]["guid"] if login in accounts else find(db, PEOPLE, login).objectGUID.raw_values[0].hex()
        # Leave alone does not authorize undoing an existing manual suspension.
        owned = previous.get(login, {}).get("resume_on_return") is True
        resume = person["status"] == "leave" and (owned or "userAccountControl" in attributes)
        applied[login] = {"guid": guid, "status": person["status"], "resume_on_return": resume}
        if owned != resume:
            # Keep a confirmed change even if the next user fails.
            save_history(history, applied)
        if person["suffix"] == STAFF:
            if person["status"] == "active":
                employees.add(dns[login])
            for level in LEVELS:
                members = teams.setdefault(level + "-" + person[level], set())
                if person["status"] == "active":
                    members.add(guid)

    # Remember the AD identity even if a later membership update has to be retried.
    if applied != previous:
        save_history(history, applied)

    # Resolve references only after all managers exist.
    for login, person in people.items():
        manager = person["manager"]
        values = [dns[manager]] if manager else []
        db.modify(dns[login], {"manager": [(MODIFY_REPLACE, values)]})
    user_dns = {applied[login]["guid"]: dn for login, dn in dns.items()}
    reconcile_teams(db, teams, user_dns, state / "directory-memberships.json")
    group(db, "Employee", employees, replace=True)
    # Only Grouper owns the members of these application groups after creation.
    for name in new_groups:
        create_group(db, name)
    admin = {dns["admin"]} if "admin" in dns else set()
    for name in ("KC Realm Admin", "Grouper Admin", "Domain Admins", "Enterprise Admins"):
        parent = "CN=Users," + BASE if name in ("Domain Admins", "Enterprise Admins") else GROUPS
        group(db, name, admin, parent=parent, remove=admin.isdisjoint(employees))
    group(db, "RabbitMQ Administrators", admin & employees, replace=True)
    group(db, "OpenBao Administrators", admin & employees, replace=True)
    print(f"Provisioned {len(dns)} people and {len(teams)} organization groups")


def directory_tls():
    return Tls(version=ssl.PROTOCOL_TLS_CLIENT, validate=ssl.CERT_REQUIRED,
               ca_certs_file="/run/configmaps/trust/ad-dc.pem")


if __name__ == "__main__":
    os.umask(0o077)
    settings = dict(line.split("=", 1) for line in (SECRETS / "ad.env").read_text().splitlines())
    tls = directory_tls()
    server = Server("dc.directory.poc.test", use_ssl=True, tls=tls, get_info=NONE, connect_timeout=10)
    with (SECRETS.parent / "init.lock").open("a") as lock:
        flock(lock, LOCK_EX)
        with Connection(server, "Administrator@directory.poc.test", settings["ADMINPASS"], auto_bind=True,
                        raise_exceptions=True, auto_referrals=False, check_names=False) as directory:
            seed(directory, settings)
