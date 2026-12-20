"""Bind Kubernetes manifests and Helm values to the running node."""

import hashlib
import json
from pathlib import Path

import yaml

from . import upstream
from .images import image_key

MANAGED_BY = "app.kubernetes.io/managed-by"
ROOT = Path(__file__).resolve().parents[2]
GATEWAY = ROOT / "gateway/config"
VALUES = {
    "envoy-gateway": GATEWAY / "controller/values.yml",
    "rls": GATEWAY / "controller/values-limits.yml",
    "headlamp": ROOT / "headlamp/config/values.yaml",
    "valkey": ROOT / "valkey/config/values.yaml",
    "cert-manager": ROOT / "cert-manager/config/values.yaml",
}


def namespaces():
    yield from yaml.safe_load_all((ROOT / "k8s/config/namespaces.yaml").read_bytes())


def values_file(name):
    return yaml.safe_load(VALUES[name].read_bytes())


def build_refs(target):
    """Group workloads by build context, including shared images."""
    return {image_key(name): ref for name, ref in image_refs(target).items()}


def chart_values(name, lab):
    """Helm receives public settings only, never the generated ACL or client passwords."""
    values = values_file(name)
    if name == "headlamp":
        values["hostAliases"] = lab["aliases"]
    if name != "envoy-gateway":
        return values
    settings = values["config"]["envoyGateway"]
    if lab is None:
        # Install the controller on its own before eg-extension is deployed.
        settings.pop("extensionManager")
    elif "rls" in lab["images"]:
        overlay = values_file("rls")["config"]["envoyGateway"]
        settings["rateLimit"] = overlay["rateLimit"]
        rls = overlay["provider"]["kubernetes"]["rateLimitDeployment"]
        image = lab["images"]["rls"]
        values["global"]["images"]["ratelimit"]["image"] = image
        tpl = rls["patch"]["value"]["spec"]["template"]
        container = tpl["spec"]["containers"][0]
        container["image"] = image
        if "@sha256:" in image:
            container["imagePullPolicy"] = "IfNotPresent"
        if image in lab.get("revisions", {}):
            tpl["metadata"]["annotations"]["poc.localhost/rls-image"] = lab["revisions"][image]
        settings["provider"]["kubernetes"]["rateLimitDeployment"] = rls
    # The upstream chart mounts its ConfigMap but does not restart the controller on changes.
    checksum = hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
    values["deployment"]["pod"]["annotations"]["poc.localhost/controller-config"] = checksum
    return values
