"""Kubernetes resources shared by the unprivileged Toolbox bootstrap steps."""

import base64
import hashlib
import json
import os
import subprocess
import time


def apply(namespace, kind, name, *, api_version="v1", **fields):
    obj = {
        "apiVersion": api_version,
        "kind": kind,
        "metadata": {"namespace": namespace, "name": name},
        **fields,
    }
    subprocess.run(["kubectl", "apply", "--server-side", "-f", "-"], input=json.dumps(obj).encode(), check=True)


def secret(namespace, name, data):
    encoded = {key: base64.b64encode(value).decode() for key, value in data.items()}
    apply(namespace, "Secret", name, data=encoded)


def generated(name):
    raw = subprocess.check_output(
        ["kubectl", "-n", "external-secrets", "get", "secret", name, "--ignore-not-found", "-o", "json"]
    )
    if not raw:
        return {}
    return {key: base64.b64decode(value, validate=True) for key, value in json.loads(raw)["data"].items()}


def oidc_secret(client):
    # The set of clients follows the approved and candidate access catalogs.
    name = ("local" if client == "client" else client) + "-oidc-client"
    previous = generated(name).get("client-secret") if os.environ.get("RENEW_POC_KEYS") == "1" else None
    source = {
        "apiVersion": "generators.external-secrets.io/v1alpha1",
        "kind": "Password",
        "name": "oidc-client",
    }
    apply(
        "external-secrets", "ExternalSecret", name, api_version="external-secrets.io/v1",
        spec={"refreshPolicy": "OnChange", "dataFrom": [{"sourceRef": {"generatorRef": source}}]},
    )
    kubectl = ["kubectl", "-n", "external-secrets"]
    if previous:
        # A separate field manager keeps a later server-side apply from clearing the annotation.
        subprocess.run(
            [*kubectl, "annotate", "--overwrite", f"externalsecret/{name}", f"force-sync={time.time_ns()}"],
            check=True,
        )
    subprocess.run([*kubectl, "wait", "--for=condition=Ready", f"externalsecret/{name}", "--timeout=90s"], check=True)
    # Ready may still describe the previous reconciliation immediately after a renewal request.
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        value = generated(name).get("client-secret")
        if value and value != previous:
            secret("poc-gateway", name, {"client-secret": value})
            return
        time.sleep(1)
    raise TimeoutError(f"No new client secret for {name}")


def valkey_credentials():
    keys = generated("runtime-keys")
    rules = ["user default reset on nopass +ping"]
    for user, permissions in (
        ("rls", "~poc:rls:* +ping +get +incrby +expire"),
        ("quota", "~poc:quota:* +ping +evalsha +eval +get +set +time"),
        ("fault", "+client|pause"),
        ("admin", "~* &* +@all"),
    ):
        password = keys[f"valkey-{user}"]
        if not password:
            raise ValueError(f"Empty Valkey password for {user}")
        digest = hashlib.sha256(password).hexdigest()
        rules.append(f"user {user} on #{digest} {permissions}")
    secret("poc-gateway", "valkey-acl", {"users.acl": ("\n".join(rules) + "\n").encode()})
    secret(
        "envoygateway-system", "rls-valkey",
        {"redis-auth": b"rls:" + keys["valkey-rls"], "quota": keys["valkey-quota"]},
    )
