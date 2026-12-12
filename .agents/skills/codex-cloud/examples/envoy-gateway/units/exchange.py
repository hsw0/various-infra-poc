"""Copy local test keys between UID 10001 tmpfs and single-owner Podman volumes."""
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path("/run/exchange")
VOLUMES = {
    "gateway-keys": Path("/resources"),
    "idp-keys": Path("/idp"),
    "client-keys": Path("/client"),
    "rls-keys": Path("/run/secrets"),
}


def copy(src, dst, restore):
    if src.is_symlink() or dst.is_symlink():
        raise ValueError(f"Unexpected symlink copying {src} to {dst}")
    if src.is_dir():
        dst.mkdir(mode=0o700, exist_ok=True)
        if restore:
            os.chown(dst, 10001, 10001)
        for child in src.iterdir():
            copy(child, dst / child.name, restore)
        return
    if not src.is_file():
        raise ValueError(f"Expected regular file at {src}")
    with src.open("rb") as inp, tempfile.NamedTemporaryFile(dir=dst.parent, delete=False) as out:
        try:
            shutil.copyfileobj(inp, out)
            out.flush()
            if restore:
                os.fchown(out.fileno(), 10001, 10001)
            os.replace(out.name, dst)
        finally:
            Path(out.name).unlink(missing_ok=True)


def main(mode):
    if mode not in ("restore", "publish"):
        raise ValueError(mode)
    os.umask(0o077)
    if mode == "restore":
        admin = ROOT / "kcp-state/admin.kubeconfig"
        for _ in range(60):
            if admin.is_file() and admin.stat().st_size:
                break
            time.sleep(1)
        else:
            raise TimeoutError("kcp admin.kubeconfig not ready")
        copy(admin, Path("/var/lib/kcp/admin.kubeconfig"), True)
    for key, private in VOLUMES.items():
        shared = ROOT / key
        if not shared.is_mount() or not private.is_mount():
            raise RuntimeError(f"Check volume and tmpfs for {key}")
        if mode == "publish":
            copy(private, shared, False)
        elif not any(private.iterdir()):
            copy(shared, private, True)


if __name__ == "__main__":
    main(sys.argv[1])
