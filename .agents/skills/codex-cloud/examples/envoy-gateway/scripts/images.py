"""Prepare two local-only image archives for lab.sh from a systemd checkout."""
import hashlib
import io
import json
import os
import subprocess
import tarfile
from pathlib import Path

lab = Path(os.environ["LAB"]).resolve()
src = lab / "src"
os.umask(0o077)


def docker(*args):
    return subprocess.check_output(["docker", *args], cwd=src).decode().strip()


def pack(tag, target):
    config = json.loads(docker("image", "inspect", tag))[0]
    layer = lab / "export.tar"
    container = docker("create", tag, "/bin/true")
    try:
        docker("export", "-o", str(layer), container)
    finally:
        docker("rm", "-v", container)
    with layer.open("rb") as fp:
        digest = hashlib.file_digest(fp, "sha256").hexdigest()
    metadata = dict(architecture=config["Architecture"], os="linux", config=config["Config"],
                    rootfs=dict(type="layers", diff_ids=["sha256:" + digest]),
                    history=[dict(created_by="codex-cloud")])
    manifest = [dict(Config="config.json", RepoTags=[target], Layers=["layer.tar"])]
    with tarfile.open(lab / "toolbox.tar", "x") as out:
        for name, obj in (("config.json", metadata), ("manifest.json", manifest)):
            data = json.dumps(obj).encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            out.addfile(info, io.BytesIO(data))
        out.add(layer, arcname="layer.tar")
    layer.unlink()


if __name__ == "__main__":
    if not (src / "toolbox/bootstrap.service").is_file():
        raise SystemExit("Expected the systemd revision under LAB/src")
    services = json.loads(docker("compose", "-f", "compose.yaml", "config", "--format", "json"))["services"]
    kcp = services["kcp"]["image"]
    if "@sha256:" not in kcp:
        raise SystemExit("Expected a digest-pinned kcp image")
    tag = "localhost/codex-cloud-" + os.urandom(6).hex()
    secret = ["--secret", f"id=build_ca,src={os.environ['BUILD_CA']}"] if os.getenv("BUILD_CA") else []
    subprocess.run(["docker", "build", *secret, "-f", "toolbox/Dockerfile", "-t", tag, "."], cwd=src, check=True)
    try:
        pack(tag, "localhost/envoygateway-poc-toolbox:0.1.0")
    finally:
        docker("image", "rm", tag)
    docker("pull", kcp)
    docker("tag", kcp, tag)
    try:
        docker("save", "-o", str(lab / "kcp.tar"), tag)
        (lab / "kcp-tag").write_text(tag, encoding="ascii")
    finally:
        docker("image", "rm", tag)
