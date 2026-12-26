"""Build matrix and immutable image references for the single-node lab."""

import hashlib
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILDS = tomllib.loads((ROOT / "k8s/images.toml").read_text())
BUILD_FOR = {app: name for name, build in BUILDS.items() for app in (name, *build.get("aliases", []))}

LOCK = ROOT / "k8s/images.lock.json"
PLATFORMS = ["linux/amd64", "linux/arm64"]


def package(repository, name):
    service = BUILDS[name].get("package", name)
    return f"ghcr.io/{repository.lower()}/{service}"


def matrix(repository, reuse=()):
    return {
        "include": [
            {
                "name": name,
                "package": package(repository, name),
                "context": build["context"],
                "file": str(Path(build["context"]) / build.get("dockerfile", "Dockerfile")),
            }
            for name, build in BUILDS.items()
            if name not in reuse
        ]
    }


def source_id(name):
    """Include tracked paths, executable bits and bytes, excluding local secrets and caches."""
    build = BUILDS[name]
    paths = build.get("sources", [build["context"] + "/"])
    tracked = subprocess.check_output(["git", "ls-files", "-z", "--", *paths]).split(b"\0")
    if not tracked[0]:
        raise SystemExit(f"No tracked build inputs for {name}")
    digest = hashlib.sha256()
    for raw in sorted(filter(None, tracked)):
        path = Path(raw.decode())
        if not path.is_file() or path.is_symlink():
            raise SystemExit(f"Missing or invalid image input: {path}")
        digest.update(raw + b"\0")
        digest.update(b"x" if path.stat().st_mode & 0o111 else b"-")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def reusable(repository, event, path=LOCK):
    """Only reuse published images for unchanged inputs in this repository."""
    if event != "push" or not path.is_file():
        return {}
    old = json.loads(path.read_bytes())
    if old.get("platforms") != PLATFORMS or set(old["images"]) != set(BUILDS):
        return {}
    validate(old)
    return {
        name: {**item, "revision": item.get("revision", old["revision"])}
        for name, item in old["images"].items()
        if item["package"] == package(repository, name) and item["source"] == source_id(name)
    }


def lock(repository, revision, directory, reuse):
    result = {
        "revision": revision,
        "platforms": PLATFORMS,
        "images": {
            name: reuse[name]
            if name in reuse
            else {
                "digest": (Path(directory) / f"{name}.digest").read_text().strip(),
                "package": package(repository, name),
                "source": source_id(name),
                "revision": revision,
            }
            for name in BUILDS
        },
    }
    validate(result)
    return result


def validate(data):
    if data.get("platforms") != PLATFORMS or set(data["images"]) != set(BUILDS):
        raise SystemExit("Unexpected image set or platform")
    if not re.fullmatch(r"[0-9a-f]{40}", data["revision"]):
        raise SystemExit("Invalid image revision")
    for name, item in data["images"].items():
        match = re.fullmatch(r"ghcr\.io/([a-z0-9-]+/[a-z0-9._-]+)/[a-z0-9-]+", item.get("package", ""))
        if not match or item["package"] != package(match[1], name):
            raise SystemExit(f"Invalid GHCR package for {name}")
        if not re.fullmatch(r"[0-9a-f]{40}", item.get("revision", data["revision"])):
            raise SystemExit(f"Invalid source revision for {name}")
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", item["digest"]) or not re.fullmatch(
            r"[0-9a-f]{64}", item["source"]
        ):
            raise SystemExit(f"Invalid digest for {name}")


def resolve(refs, path=LOCK):
    data = json.loads(path.read_bytes())
    validate(data)
    images = {}
    for name, ref in refs.items():
        if ref.startswith("localhost/"):
            item = data["images"][BUILD_FOR[name]]
            ref = item["package"] + "@" + item["digest"]
        images[name] = ref
    return images


def check(path):
    data = json.loads(path.read_bytes())
    validate(data)
    changed = [name for name, item in data["images"].items() if source_id(name) != item["source"]]
    if changed:
        raise SystemExit("Image inputs changed: " + ", ".join(changed))
    print(f"Verified {len(data['images'])} digests and source trees for {data['revision']}")


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["matrix", repository, event]:
            print(json.dumps(matrix(repository, reusable(repository, event)), separators=(",", ":")))
        case ["lock", repository, event, revision, directory]:
            result = lock(repository, revision, directory, reusable(repository, event))
            print(json.dumps(result, indent=2, sort_keys=True))
        case ["check", *args] if len(args) <= 1:
            check(Path(args[0]) if args else LOCK)
        case _:
            raise SystemExit(
                "Usage: python3 -m scripts.k8s.images matrix OWNER/REPO EVENT | lock OWNER/REPO EVENT SHA DIR | check [FILE]"
            )
