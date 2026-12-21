"""Stage the approved directory tokens on tmpfs and their hashes for the SCIM database."""

import hashlib
import json
from pathlib import Path
import re
import sys

from .kube import generated_password
from .permissions import COMPONENT_NAME


def prepare(state: Path, destination: Path):
    catalog = json.loads((state / "kube/permissions.json").read_bytes())
    rows = []
    for directory in catalog["directories"].values():
        service = directory["service"]
        if not COMPONENT_NAME.fullmatch(service):
            raise ValueError("Invalid SCIM service name")
        name = f"scim-{service}-token"
        token = generated_password(name, "scim-token", "token", policy="CreatedOnce")
        if not re.fullmatch(rb"[a-f0-9]{48}", token):
            raise ValueError(f"Invalid token from {name}")
        (destination / name).write_bytes(token)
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
