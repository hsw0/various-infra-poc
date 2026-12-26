"""Snapshot the public Kustomize inputs, including edits in the working tree."""

import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml


def tracked(*patterns):
    paths = subprocess.check_output(["git", "ls-files", "-z", "--", *patterns]).split(b"\0")
    return [Path(path.decode()) for path in paths if path]


def config_files(root, generators, clients):
    files = set(clients)
    for path in generators:
        files.add(path)
        for config in yaml.safe_load((root / path).read_bytes())["configMapGenerator"]:
            for entry in config["files"]:
                files.add(path.parent / entry.split("=", 1)[-1])
    return files


def snapshot(parent):
    root = Path.cwd()
    files = config_files(root, tracked(":(glob)*/kustomization.yaml"),
                         tracked(":(glob)keycloak/mounts/realms/world/clients/*.yaml"))
    files.update(tracked(":(glob)gateway/config/routes/*.yml", ":(glob)gateway/config/limits/*.yml",
                         ":(glob)gateway/config/identity/*.yml", ":(glob)gateway/config/errors/*.yml"))
    files.update(map(Path, ["gateway/config/observability/aspire.yml", "ad/mounts/service-access.sh",
                            "otel-collector/mounts/collector.yaml"]))
    digest = hashlib.sha256()
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        stage = Path(tmp)
        for path in sorted(files):
            if path.is_absolute() or ".." in path.parts or not path.is_file() or path.resolve() != root / path:
                sys.exit(f"Expected a regular file: {path}")
            dest = stage / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(path, dest)
            digest.update(bytes(path) + b"\0" + bytes([bool(dest.stat().st_mode & 0o111)]))
            digest.update(hashlib.sha256(dest.read_bytes()).digest())
        result = parent / digest.hexdigest()[:24]
        if not result.exists():
            stage.rename(result)
        return result.resolve()


if __name__ == "__main__":
    print(snapshot(Path(sys.argv[1])))
