"""Run in the disposable toolbox. Pipe stdout directly to kubectl."""
import base64
import json
import os
from pathlib import Path
import yaml
from bootstrap.__main__ import initialize, MANIFESTS, IDP, CLIENT

os.umask(0o077)
for path in (MANIFESTS.parent, IDP, CLIENT):
    path.mkdir(exist_ok=True)
initialize()
items = [yaml.safe_load(p.read_text()) for p in sorted(MANIFESTS.glob("*.yaml"))]
for ns, name, files in [("poc", "idp", [IDP / "idp.p12"]),
                        ("envoy-gateway-system", "client", [CLIENT / "ca.pem", CLIENT / "jwt.pem"])]:
    items.append(dict(apiVersion="v1", kind="Secret", metadata=dict(namespace=ns, name=name),
                      data={p.name: base64.b64encode(p.read_bytes()).decode() for p in files}))
print(json.dumps(dict(apiVersion="v1", kind="List", items=items)))
