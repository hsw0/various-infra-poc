"""Build directly into the node's CRI image store, one project context at a time."""

import os
import subprocess
import sys

from scripts.k8s.manifests import builds
from scripts.k8s.runtime import node_arch


def build(cluster, target):
    stage = target.partition(":")[2]
    for name, spec in builds(target).items():
        context, tag = spec["context"], spec["tag"]
        print(f"[build] {name} -> {stage or tag}", flush=True)
        dockerfile = os.path.join(context, spec.get("dockerfile", "Dockerfile"))
        args = ["docker", "buildx", "build", context, "--platform", f"linux/{node_arch()}", "--file", dockerfile]
        if stage:
            subprocess.run([*args, "--target", stage, "--output=type=cacheonly"], check=True)
            return
        # Stream into the node instead of loading a second copy into the Docker image store.
        args.extend(["--tag", tag, "--output=type=docker,dest=-"])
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
