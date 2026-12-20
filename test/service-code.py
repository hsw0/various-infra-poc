"""Verify the ownership and permissions recorded in each running container."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.k8s import engine

paths = {
    "ad": ["/usr/sbin/samba", "/entrypoint.sh"],
    "backstage": [
        "/usr/bin/node-24",
        "/app/packages/backend/src/index.ts",
        "/app/packages/app/dist",
        "/app/packages/backend/node_modules/@backstage/backend-defaults/dist",
    ],
    "grouper-web": [
        "/usr/local/bin/start-tomcat",
        "/opt/tomcat/bin/catalina.sh",
        "/opt/tomcat/lib/catalina.jar",
        "/opt/grouper/grouperWebapp/WEB-INF/lib",
        "/opt/grouper/grouperWebapp/WEB-INF/classes",
    ],
    "keycloak": [
        "/usr/lib/jvm/java-25-openjdk/bin/java",
        "/opt/keycloak/bin",
        "/opt/keycloak/lib",
        "/opt/keycloak/providers",
    ],
    "mailpit": ["/mailpit"],
    "mock-idp": ["/app/libs", "/app/classes"],
    "envoy-gateway": ["/usr/local/bin/envoy-gateway"],
    "envoy": ["/usr/local/bin/envoy"],
    "postgres": ["/usr/lib/postgresql/17/bin/postgres"],
    "relay": ["/usr/local/bin/relay"],
    "scim-server-impl-go": ["/server"],
    "scim-server-ui-spring": ["/app/app.jar"],
    "toolbox": ["/usr/sbin/sshd", "/usr/sbin/sssd"],
}

paths["grouper-worker"] = paths["grouper-web"]

# Inspect metadata in the running mount namespace, including distroless images.
# Do not transfer application code or require a shell inside the workload.
pods = [
    pod
    for ns in engine.manifests.by_namespace(paths)
    for pod in json.loads(engine.output([*engine.KUBECTL, "-n", ns, "get", "pods", "-o", "json"]))["items"]
]
ids = {
    c["name"]: c["containerID"].removeprefix("containerd://")
    for pod in pods
    if "deletionTimestamp" not in pod["metadata"]
    for c in pod["status"].get("containerStatuses", [])
    if c.get("ready")
}
tasks = engine.output([*engine.NODE, "ctr", "tasks", "ls"]).splitlines()[1:]
pids = {task: pid for task, pid, status in map(str.split, tasks) if status == "RUNNING"}
for service, files in paths.items():
    pid = pids[ids[service]]
    assert pid.isdigit()
    roots = [f"/proc/{pid}/root{path}" for path in files]
    # A separately mounted, read-only config is owned by the checkout user.
    # Check its mode along with the rest, but only require root ownership of image code.
    ownership = ["(", "!", "-user", "0", "-o", "!", "-group", "0", ")"]
    if service in {"grouper-web", "grouper-worker"}:
        loader = "/opt/grouper/grouperWebapp/WEB-INF/classes/grouper-loader.properties"
        (pod,) = [
            p["spec"]
            for p in pods
            if p["spec"]["containers"][0]["name"] == service and "deletionTimestamp" not in p["metadata"]
        ]
        (mount,) = [m for m in pod["containers"][0]["volumeMounts"] if m["mountPath"] == loader]
        assert mount["readOnly"]
        ownership.extend(["-a", "!", "-path", f"/proc/{pid}/root{loader}"])
    invalid = subprocess.check_output(
        [
            *engine.EXEC,
            "find",
            *roots,
            "(",
            *ownership,
            "-o",
            "(",
            "!",
            "-type",
            "l",
            "-a",
            "-perm",
            "/022",
            ")",
            ")",
            "-print",
        ],
        text=True,
    )
    if invalid:
        raise AssertionError(f"{service}: unexpected service code permissions on {invalid.splitlines()[0]}")
    print(f"{service}: verified service code")
