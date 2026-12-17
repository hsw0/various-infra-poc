"""Validate both HR files before preparing AD, demo sign-ins and the Backstage directory."""
import csv
import json
from pathlib import Path
import re

import yaml

SOURCE = Path("/opt/poc/ad")
STATE = Path("/var/lib/poc")
STAFF = "example.org"
LEVELS = ("division", "department", "team")
FIELDS = {"employee_id", "status", "login", "given", "family", "display", "title", "department",
          "grade", "job_family", "manager"}


def valid_login(value):
    # A login is also the Keycloak username, email local part and Backstage User name.
    return (isinstance(value, str) and ".." not in value
            and re.fullmatch(r"[a-z][a-z0-9.-]{1,18}[a-z0-9]", value) is not None)


def read_people(source):
    people = {}
    ids = set()
    for name, suffix in (("staff", STAFF), ("contractors", "xwf.example.org")):
        path = source / f"{name}.psv"
        fields = FIELDS | {"division", "team"} if suffix == STAFF else FIELDS
        with path.open(encoding="utf-8", newline="") as data:
            reader = csv.DictReader(data, delimiter="|", strict=True)
            if set(reader.fieldnames or []) != fields or len(reader.fieldnames) != len(fields):
                raise ValueError(f"{path}: expected unique columns {sorted(fields)}")
            for row in reader:
                where = f"{path}:{reader.line_num}"
                if None in row or None in row.values():
                    raise ValueError(f"{where}: wrong number of columns")
                for field, value in row.items():
                    if (not value and field != "manager") or value.strip() != value or not value.isprintable():
                        raise ValueError(f"{where}: invalid {field}")
                login = row["login"]
                if not valid_login(login) or login in {
                    "administrator", "guest", "krbtgt", "employee"
                } or (login == "admin" and suffix != STAFF):
                    raise ValueError(f"{where}: invalid or reserved login {login}")
                if login in people:
                    raise ValueError(f"{where}: duplicate login {login}")
                employee_id = row["employee_id"]
                if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,15}", employee_id) or employee_id in ids:
                    raise ValueError(f"{where}: invalid or duplicate employee_id for {login}")
                if row["status"] not in ("active", "leave", "departed"):
                    raise ValueError(f"{where}: expected status active, leave or departed")
                for level in LEVELS:
                    if level in row and not re.fullmatch(r"[\w.-]{1,48}", row[level]):
                        raise ValueError(f"{where}: invalid {level} group")
                ids.add(employee_id)
                people[login] = dict(row, suffix=suffix)
    return people


def identity_records(people):
    return {login: {key: row[key] for key in ("employee_id", "suffix", "status")}
            for login, row in people.items()}


def validate_catalog(catalog, *, source=SOURCE, state=STATE):
    people = read_people(source)
    history = state / "kube/roster.json"
    if not history.exists() and (state / "directory-accounts.json").exists():
        raise ValueError("Missing roster history for an existing directory. Restore kube/roster.json.")
    if history.exists():
        for login, old in json.loads(history.read_bytes()).items():
            if login not in people:
                raise ValueError(f"Missing roster row for {login}. Keep the row and set leave or departed explicitly.")
            row = people[login]
            if old["employee_id"] != row["employee_id"] or old["suffix"] != row["suffix"]:
                raise ValueError(f"Cannot reassign login {login} to another identity")
            if old["status"] == "departed" and row["status"] != "departed":
                raise ValueError(f"Cannot reuse departed login {login}")

    staff = {login for login, row in people.items() if row["suffix"] == STAFF}
    active = {login for login in staff if people[login]["status"] == "active"}
    if not active:
        raise ValueError("At least one active employee is required")
    # User and group sAMAccountNames share one case-insensitive namespace in AD.
    groups = [rule["directoryGroup"] for rule in catalog["requests"].values() if "directoryGroup" in rule]
    groups.extend(f"{level}-{people[login][level]}" for login in staff for level in LEVELS)
    names = {}
    for group in groups:
        key = group.casefold()
        if key in people or names.setdefault(key, group) != group:
            raise ValueError(f"Conflicting AD account or group name: {group}")
    for login, row in people.items():
        manager = row["manager"]
        if manager and (manager not in staff or (row["status"] == "active" and manager not in active)):
            raise ValueError(f"{login}: unknown or inactive manager {manager}")
    for login in people:
        seen = set()
        manager = login
        while manager:
            if manager in seen:
                raise ValueError(f"{login}: manager cycle involving {manager}")
            seen.add(manager)
            manager = people[manager]["manager"]

    reviewers = {"licenseOperators": catalog["licenseOperators"]}
    reviewers.update({name: rule["approvers"] for name, rule in catalog["requests"].items()})
    reviewers.update({item["id"]: item["approvers"] for item in catalog["products"] if "seats" in item})
    for name, logins in reviewers.items():
        unknown = set(logins) - active
        if unknown:
            raise ValueError(f"{name}: expected active employees as reviewers or operators, check {sorted(unknown)}")
    return people


def current_catalog(state):
    candidate = state / "kube/candidate/permissions.json"
    return json.loads((candidate if candidate.exists() else state / "kube/permissions.json").read_bytes())


def backstage_people(people):
    yield dict(apiVersion="backstage.io/v1alpha1", kind="Group", metadata={"name": "employees"},
               spec={"type": "organization", "children": []})
    for login, row in people.items():
        if row["suffix"] == STAFF and row["status"] == "active":
            profile = dict(displayName=row["display"], email=f"{login}@{STAFF}")
            yield dict(apiVersion="backstage.io/v1alpha1", kind="User", metadata={"name": login},
                       spec={"profile": profile, "memberOf": ["employees"]})


def publish(path, text, mode=0o600):
    pending = path.with_name(path.name + ".tmp")
    pending.write_text(text, encoding="utf-8")
    pending.chmod(mode)
    pending.replace(path)


def prepare(*, source=SOURCE, state=STATE):
    people = validate_catalog(current_catalog(state), source=source, state=state)
    root = state / "credentials"
    password = (root / "demo-password").read_text()
    accounts = "".join(f"{login}@{row['suffix']} {password}\n" for login, row in people.items()
                       if row["status"] == "active" and login != "admin")
    users = yaml.safe_dump_all(backstage_people(people), allow_unicode=True, sort_keys=False)
    employment = {status: sorted(login for login, row in people.items() if row["status"] == status)
                  for status in ("leave", "departed")}
    # sync_access runs as the unprivileged owner of the private kube directory.
    publish(state / "kube/roster.json", json.dumps(identity_records(people)) + "\n", 0o644)
    publish(state / "kube/employment.json", json.dumps(employment) + "\n")
    publish(root / "demo-accounts", accounts)
    publish(root / "backstage-people.yaml", users)


if __name__ == "__main__":
    prepare()
