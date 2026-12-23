"""Stage the approved directory tokens on tmpfs and their hashes for the SCIM database."""

import hashlib
import json
from pathlib import Path
import re
import sys

from . import kube
from .permissions import COMPONENT_NAME


def bearer_token(directory):
    service = directory["service"]
    ref = directory.get("secretRef")
    if ref is None:
        token = kube.generated_password(f"scim-{service}-token", "scim-token", "token", policy="CreatedOnce")
    else:
        token = kube.generated(ref["name"]).get(ref["key"], b"")
    if not re.fullmatch(rb"[A-Za-z0-9._~+/-]+=*", token):
        raise ValueError(f"{service}: missing or invalid SCIM bearer credential")
    return token


def prepare(state: Path, destination: Path):
    catalog = json.loads((state / "kube/permissions.json").read_bytes())
    rows = []
    for directory in catalog["directories"].values():
        service = directory["service"]
        if not COMPONENT_NAME.fullmatch(service):
            raise ValueError("Invalid SCIM service name")
        name = f"scim-{service}-token"
        token = bearer_token(directory)
        (destination / name).write_bytes(token)
        if directory.get("usesSandbox", True):
            rows.append({
                "service": service, "workspace_id": directory["workspace"], "label": directory["directory"],
                "token_hash": hashlib.sha256(token).hexdigest(),
            })

    # Publish all hashes together, including when a catalog is promoted on a running database.
    target = state / "credentials/scim-directories.json"
    pending = target.with_suffix(".tmp")
    pending.write_text(json.dumps(rows))
    pending.replace(target)


if __name__ == "__main__":
    prepare(Path("/var/lib/poc"), Path(sys.argv[1]))
