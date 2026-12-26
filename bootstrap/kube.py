"""Kubernetes resources shared by the unprivileged Toolbox bootstrap steps."""

import base64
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


def generated_password(name, generator, key, *, policy, renew=False):
    previous = generated(name).get(key) if renew else None
    source = {
        "apiVersion": "generators.external-secrets.io/v1alpha1",
        "kind": "Password",
        "name": generator,
    }
    apply(
        "external-secrets", "ExternalSecret", name, api_version="external-secrets.io/v1",
        spec={"refreshPolicy": policy, "dataFrom": [{"sourceRef": {"generatorRef": source}}]},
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
        value = generated(name).get(key)
        if value and value != previous:
            return value
        time.sleep(1)
    raise TimeoutError(f"Timed out waiting for ESO to issue {name}")


def oidc_secret(client):
    # The set of clients follows the approved and candidate access catalogs.
    name = ("local" if client == "client" else client) + "-oidc-client"
    # OpenBao persists its client secret during one-time initialization.
    renew = client != "openbao" and os.environ.get("RENEW_POC_KEYS") == "1"
    value = generated_password(
        name, "oidc-client", "client-secret", policy="OnChange", renew=renew
    )
    secret("poc-gateway", name, {"client-secret": value})


def valkey_credentials():
    keys = generated("runtime-keys")
    users = {name: keys[f"valkey-{name}"] for name in ("default", "rls", "quota", "fault", "admin")}
    if not all(users.values()):
        raise ValueError("Missing Valkey user password")
    secret("poc-gateway", "valkey-users", users)
    secret(
        "envoygateway-system", "rls-valkey",
        {"redis-auth": b"rls:" + users["rls"], "quota": users["quota"]},
    )
