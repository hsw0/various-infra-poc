"""Build directly into the node's CRI image store, one project context at a time."""

import os
import socket
import subprocess
import sys

from scripts.k8s.images import CONTEXTS, DOCKERFILES
from scripts.k8s.manifests import GROUPS, build_refs


def build(node, target):
    ctl = [".local/codex-cloud/k3s/buildctl", "--addr", "docker-container://" + node]
    opts = []
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy"):
        if os.getenv(key):
            opts.extend(["--opt", f"build-arg:{key}={os.environ[key]}"])
    if any(os.getenv(k, "").startswith("http://proxy:") for k in ("HTTP_PROXY", "HTTPS_PROXY")):
        opts.extend(["--opt", "add-hosts=proxy=" + socket.gethostbyname("proxy")])
    ca = os.getenv("CODEX_BUILD_CA", "/etc/ssl/certs/ca-certificates.crt")
    workload, _, stage = target.partition(":")
    if target in GROUPS:
        images = build_refs(target)
    else:
        images = {workload: build_refs("all")[workload]}
    for name, context in CONTEXTS.items():
        if name not in images:
            continue
        print(f"[build] {name} -> {stage or images[name]}", flush=True)
        args = [
            *ctl,
            "build",
            "--progress=plain",
            "--frontend=dockerfile.v0",
            "--local",
            f"context={context}",
            "--local",
            f"dockerfile={context}",
            *opts,
        ]
        if stage:
            args.extend(["--opt", f"target={stage}"])
        else:
            args.extend(["--output", f"type=image,name={images[name]},unpack=true"])
        if name in DOCKERFILES:
            args.extend(["--opt", f"filename={DOCKERFILES[name]}"])
        if name != "relay":
            args.extend(["--secret", f"id=build_ca,src={ca}"])
        # Do not print the command line on failure. Proxy URLs may be private.
        result = subprocess.run(args, check=False)
        if result.returncode:
            sys.exit(f"Build failed: {name}")
        if stage:
            return
        # Kubelet may GC an early build while later groups are still compiling.
        # Only local tags need protection. Pinned registry digests can be pulled again.
        subprocess.run(
            ["docker", "exec", node, "k3s", "ctr", "images", "label", images[name], "io.cri-containerd.pinned=pinned"],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        # Opt in on small, disposable nodes. Release intermediate BuildKit
        # snapshots only after the runtime has a reference to the final image.
        if os.getenv("POC_COMPACT_BUILD") == "1":
            subprocess.run([*ctl, "prune", "--all"], check=True, stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    build(*sys.argv[1:])
