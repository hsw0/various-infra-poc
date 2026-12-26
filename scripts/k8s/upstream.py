"""Fetch pinned upstream artifacts into this checkout only."""

import hashlib
import os
import platform
import subprocess
import tarfile
import tempfile
from pathlib import Path

import yaml

from .runtime import ASSETS, ROOT, architecture

PINS = yaml.safe_load((ROOT / "k8s/upstream.yaml").read_bytes())
CRDS = ("gateway-api-crds", "envoy-gateway-crds", "cert-manager-crds", "external-secrets-crds")
EG_NAMESPACE = "envoygateway-system"
GATEWAY_NAMESPACE = "poc-gateway"
APP_CHARTS = {
    "envoy-gateway": EG_NAMESPACE, "headlamp": "headlamp", "valkey": GATEWAY_NAMESPACE,
    "otel-collector": "observability", "otel-target-allocator": "observability", "vault": "vault",
}
CHARTS = {
    **APP_CHARTS, "cert-manager": "cert-manager", "external-secrets": "external-secrets",
    "knative-operator": "knative-operator",
}


def matches(path, digest):
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest


def fetch(key, path):
    pin = PINS[key]
    if matches(path, pin["sha256"]):
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as staging:
        tmp = Path(staging) / path.name
        if pin["url"].startswith("oci://"):
            # Check the compressed chart layer, not the OCI index.
            subprocess.run(
                [helm(), "pull", pin["url"], "--version", pin["version"], "--destination", staging],
                check=True,
                env=helm_env(),
            )
            (tmp,) = Path(staging).glob("*.tgz")
        else:
            subprocess.run(
                [
                    "curl",
                    "-q",
                    "-fsSL",
                    "--proto",
                    "=https",
                    "--proto-redir",
                    "=https",
                    "--retry",
                    "3",
                    "--output",
                    str(tmp),
                    pin["url"],
                ],
                check=True,
            )
        if not matches(tmp, pin["sha256"]):
            raise SystemExit("SHA-256 mismatch for " + key)
        tmp.replace(path)
    return path


def crd_filename(key):
    return key.removesuffix("-crds") + ".yaml"


def helm_env():
    env = os.environ.copy()
    env["HELM_PLUGINS"] = str(ASSETS / "helm-plugins")
    for folder in ("cache", "config", "data"):
        env["HELM_" + folder.upper() + "_HOME"] = str(ASSETS.parent / "helm" / folder)
    return env


def helm(target=None):
    # Chart downloads and templates run on the host. Releases run inside the Linux node.
    target = target or f"{platform.system().lower()}-{architecture(platform.machine())}"
    key = f"helm-{target}"
    if key not in PINS:
        raise SystemExit(f"Unsupported Helm platform: {target}")
    binary = ASSETS / key
    digest = PINS[key]["executable"]
    if not matches(binary, digest):
        ASSETS.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ASSETS) as staging:
            archive = fetch(key, Path(staging) / "helm.tar.gz")
            tmp = Path(staging) / "helm"
            with tarfile.open(archive, "r:gz") as tar:
                tmp.write_bytes(tar.extractfile(f"{target}/helm").read())
            if not matches(tmp, digest):
                raise SystemExit("Invalid Helm binary")
            tmp.chmod(0o755)
            tmp.replace(binary)
    return binary


def chart(name):
    if name not in CHARTS:
        raise ValueError(name)
    if name == "cert-manager":
        plugin = Path("helm-plugins/manual-metrics/plugin.yaml")
        (ASSETS / plugin).parent.mkdir(parents=True, exist_ok=True)
        (ASSETS / plugin).write_bytes((ROOT / "cert-manager/config" / plugin).read_bytes())
    return fetch(name, ASSETS / f"{name}-{PINS[name]['version']}.tgz")


def image_defaults(name):
    """Read registry and repository from the same verified chart Helm will install."""
    with tarfile.open(chart(name), "r:gz") as archive:
        return yaml.safe_load(archive.extractfile(f"{name}/values.yaml"))["image"]


def chart_flags(name):
    return ["--post-renderer", "manual-metrics"] if name == "cert-manager" else []


def generator_crds():
    """Use only the CRDs required by ESO's namespaced Password generator."""
    name = "external-secrets"
    args = [helm(), "template", name, chart(name), "--namespace", CHARTS[name]]
    for resource in ("externalsecret", "password", "generatorstate"):
        args.extend(["--show-only", f"templates/crds/{resource}.yaml"])
    return subprocess.check_output(args, env=helm_env())
