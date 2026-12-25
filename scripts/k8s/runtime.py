"""Select the checkout's node. Never fall back to the user's current kubectl context."""

import hashlib
import os
import subprocess
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECKOUT = hashlib.sha256(str(ROOT).encode()).hexdigest()[:12]
PROVIDER = os.environ.get("POC_PROVIDER", "kind")
STATE_DIR = ROOT / ".local" / PROVIDER

if PROVIDER == "kind":
    ASSETS = STATE_DIR / "assets"
    STATE = STATE_DIR / "lab.json"
    NAME = f"poc-{CHECKOUT}-control-plane"
    RUNTIME = os.environ.get("KIND_EXPERIMENTAL_PROVIDER", "docker")
    if RUNTIME not in {"docker", "podman"}:
        raise SystemExit(f"Unsupported kind provider: {RUNTIME}")
    EXEC = NODE = [RUNTIME, "exec", "-i", NAME]
    KUBECONFIG = "/etc/kubernetes/admin.conf"
elif PROVIDER == "codex-cloud":
    ASSETS = STATE_DIR / "k3s"
    STATE = STATE_DIR / "k3s-lab.json"
    NAME = f"envoygateway-cloud-{CHECKOUT}-k3s"
    EXEC = ["docker", "--host=unix:///var/run/docker.sock", "exec", "-i", NAME]
    NODE = [*EXEC, "k3s"]
    KUBECONFIG = "/etc/rancher/k3s/k3s.yaml"
else:
    raise SystemExit(f"Unknown POC_PROVIDER: {PROVIDER}")


KUBECTL = [*NODE, "kubectl", f"--kubeconfig={KUBECONFIG}"]


def architecture(machine):
    return {"x86_64": "amd64", "aarch64": "arm64"}.get(machine, machine)


@cache
def node_arch():
    # The interactive exec transport would otherwise consume values piped to Helm with -f -.
    machine = subprocess.check_output([*EXEC, "uname", "-m"], stdin=subprocess.DEVNULL, text=True).strip()
    return architecture(machine)
