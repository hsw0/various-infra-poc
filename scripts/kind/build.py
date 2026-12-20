"""Build directly into the node's CRI image store, one project context at a time."""

import os
import subprocess
import sys

from scripts.k8s.images import CONTEXTS, DOCKERFILES
from scripts.k8s.manifests import GROUPS, build_refs
from scripts.k8s.runtime import node_arch


def build(cluster, target):
    workload, _, stage = target.partition(":")
    refs = build_refs(target) if target in GROUPS else {workload: build_refs("all")[workload]}
    for name, context in CONTEXTS.items():
        if name not in refs:
            continue
        print(f"[build] {name} -> {stage or refs[name]}", flush=True)
        dockerfile = os.path.join(context, DOCKERFILES.get(name, "Dockerfile"))
        args = ["docker", "buildx", "build", context, "--platform", f"linux/{node_arch()}", "--file", dockerfile]
        if stage:
            subprocess.run([*args, "--target", stage, "--output=type=cacheonly"], check=True)
            return
        # Stream into the node instead of loading a second copy into the Docker image store.
        args.extend(["--tag", refs[name], "--output=type=docker,dest=-"])
        with subprocess.Popen(args, stdout=subprocess.PIPE) as producer:
            try:
                subprocess.run(
                    ["kind", "load", "image-archive", "--name", cluster, "/dev/stdin"],
                    stdin=producer.stdout,
                    check=True,
                )
            finally:
                producer.stdout.close()
            if producer.wait():
                sys.exit(f"Build failed: {name}")


if __name__ == "__main__":
    build(*sys.argv[1:])
