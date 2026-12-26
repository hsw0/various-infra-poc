"""Kubernetes resources shared by the unprivileged Toolbox bootstrap steps."""

import base64
import json
import subprocess


def generated(name, namespace="external-secrets"):
    raw = subprocess.check_output(
        ["kubectl", "-n", namespace, "get", "secret", name, "--ignore-not-found", "-o", "json"]
    )
    if not raw:
        return {}
    return {key: base64.b64decode(value, validate=True) for key, value in json.loads(raw)["data"].items()}
