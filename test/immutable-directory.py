"""Run with --demo on an otherwise idle local stack with Grouper's one-minute worker."""

from contextlib import ExitStack, contextmanager
import json
import os
import subprocess
import sys
import time
from urllib.error import HTTPError
from uuid import UUID, uuid4

if not __debug__ or sys.argv[1:] != ["--demo"]:
    sys.exit("Run python3 test/immutable-directory.py --demo only on the disposable demo stack")

from keycloak_admin import admin_token, root, world_request

pod_exec = [os.getenv("CONTAINER_ENGINE", "./scripts/k8s/engine.py"), "exec", "-T"]
label = "guid" + uuid4().hex[:12]


def get(path):
    with world_request(admin_token(), path) as response:
        return json.load(response)


def remove(path):
    try:
        with world_request(admin_token(), path, "DELETE"):
            pass
    except HTTPError as error:
        # Keycloak can discard an imported user when it no longer finds the LDAP entry.
        if error.code != 404:
            raise


def last_run():
    sql = """SELECT id, status, update_count,
                    job_message LIKE '%remaining=0 users=% groups=%' AS has_summary
             FROM grouper.grouper_loader_log
             WHERE job_name = 'OTHER_JOB_adConsistencyGuidInitializer' AND ended_time IS NOT NULL
             ORDER BY ended_time DESC LIMIT 1"""
    return subprocess.check_output(
        pod_exec + ["toolbox", "poc-runtime", "psql", "-qAt", "-d", "grouper", "-c", sql], cwd=root, text=True,
    ).strip().split("|")


def next_run(previous, expected=None):
    deadline = time.monotonic() + 100
    while time.monotonic() < deadline:
        run = last_run()
        if run[0] != previous[0]:
            assert run[1] == "SUCCESS", run
            assert run[3] == "t", ("Missing per-OU counts in daemon history", run)
            if expected is not None:
                assert run[2] == str(expected), ("Unexpected number of changes", run)
            return run
        time.sleep(3)
    raise TimeoutError("No completed one-minute adConsistencyGuidInitializer job")


@contextmanager
def directory_pair():
    fixture = (root / "test/immutable-ldap.py").read_text()
    cmd = pod_exec + ["toolbox", "/poc/.venv/bin/python", "-c", fixture, label]
    with subprocess.Popen(cmd, cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
        def read(operation="read"):
            print(operation, file=child.stdin, flush=True)
            return json.loads(child.stdout.readline())

        try:
            yield read
        finally:
            child.stdin.close()  # EOF also runs the LDAP cleanup if this test fails.
            if child.wait():
                raise RuntimeError("Check the temporary directory objects for " + label)


def find(login):
    return get("/users?exact=true&username=" + login)


def imported_user(cleanup):
    records = find(label)
    if not records:
        return None
    (user,) = records
    assert user["username"] == label and user["email"] == label + "@xwf.example.org"
    cleanup.callback(remove, "/users/" + user["id"])
    return user["id"]


def remove_group(identifier):
    path = "/groups/" + identifier
    try:
        group = get(path)
    except HTTPError as error:
        if error.code == 404:
            return  # The test failed before Keycloak imported the group.
        raise
    assert group["path"] in ("/ldap/g" + label, "/ldap/rg" + label)
    remove(path)


def check_identity(login, group_name):
    profile = get(user_path)
    assert profile["federationLink"] == ad["id"] and not profile["enabled"]
    assert profile["username"] == login, "Lookup by LDAP_ID returned a stale sAMAccountName"
    assert profile["email"] == label + "@xwf.example.org"
    for attr in ("LDAP_ID", "mS-DS-ConsistencyGuid"):
        assert profile["attributes"][attr] == [user_guid], attr
    (membership,) = [g for g in get(user_path + "/groups") if g["path"] == "/ldap/" + group_name]
    if membership["id"] != group_guid:
        cleanup.callback(remove_group, membership["id"])
        raise AssertionError("The temporary group was not imported by consistency GUID")
    # Evaluate the actual OIDC mapper without enabling the account or issuing login credentials.
    token = get(f"/clients/{client['id']}/evaluate-scopes/generate-example-id-token?userId={user_id}")
    assert token["sub"] == user_guid
    assert token["preferred_username"] == login


(ad,) = get("/components?type=org.keycloak.storage.UserStorageProvider")
assert ad["config"]["connectionUrl"] == ["ldaps://dc.directory.poc.test:636"]
assert ad["config"]["editMode"] == ["READ_ONLY"]
assert ad["config"]["uuidLDAPAttribute"] == ["mS-DS-ConsistencyGuid"]
(client,) = get("/clients?clientId=grouper")
assert not find(label) and not find("r" + label)

# Start just after a real completion so the missing-value search cannot race the next tick.
baseline = next_run(last_run())
# Remove the AD entries first. Deleting a Keycloak group can import its LDAP members again.
with ExitStack() as cleanup, directory_pair() as read:
    original = read()
    (user_bytes,), (group_bytes,) = original["user"], original["group"]
    user_guid = str(UUID(bytes_le=bytes.fromhex(user_bytes)))
    group_guid = str(UUID(bytes_le=bytes.fromhex(group_bytes)))
    assert user_guid != group_guid
    cleanup.callback(remove_group, group_guid)
    assert not imported_user(cleanup), "Keycloak imported a user without a consistency GUID"
    assert read() == original
    print("Uninitialized user excluded from Keycloak", flush=True)

    first = next_run(baseline, 2)
    initialized = {"user": [user_bytes, user_bytes], "group": [group_bytes, group_bytes]}
    assert read() == initialized
    user_id = imported_user(cleanup)
    assert user_id, "Keycloak did not import the initialized user"
    user_path = "/users/" + user_id
    check_identity(label, "g" + label)
    assert read("rename") == initialized
    # Query the imported ID first. A lookup by the new login could refresh the local username itself.
    check_identity("r" + label, "rg" + label)
    assert not find(label), "The old sAMAccountName still resolves"
    (renamed,) = find("r" + label)
    assert renamed["id"] == user_id
    print("User and group renamed, username updated, LDAP_ID, mS-DS-ConsistencyGuid, group ID and sub preserved.", flush=True)

    next_run(first, 0)
    assert read() == initialized
    check_identity("r" + label, "rg" + label)
print("Second job made no changes. Temporary Keycloak and directory records removed.")
