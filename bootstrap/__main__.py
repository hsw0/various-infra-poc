"""Prepare shared volumes, local identities and policies for the node."""

import base64
import json
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from .kube import apply, oidc_secret, valkey_credentials

RUNTIME = Path("/var/lib/poc/kube")
PEM = serialization.Encoding.PEM


def prepare_volumes():
    # A read-only consumer may have mounted an empty volume first.
    RUNTIME.mkdir(exist_ok=True)
    volumes = (RUNTIME, Path("/eg-extension"), Path("/metrics"))
    for path in volumes:
        os.chown(path, 10001, 10001)
    os.setgroups([])
    os.setgid(10001)
    os.setuid(10001)
    for path in volumes:
        path.chmod(0o750)


def initialize():
    gateway_ca = Path("/run/configmaps/trust/gateway.pem").read_text()
    if not gateway_ca:
        raise ValueError("The gateway ClusterTrustBundle is not projected")
    apply("poc-gateway", "ConfigMap", "local-idp-ca", data={"ca.crt": gateway_ca})
    oidc_secret("client")

    path = RUNTIME / "jwt.pem"
    if os.environ.get("RENEW_POC_KEYS") == "1" or not path.exists():
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pending = path.with_suffix(".tmp")
        pending.write_bytes(key.private_bytes(PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        pending.replace(path)
    else:
        key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    numbers = key.public_key().public_numbers()

    def uint(n):
        return base64.urlsafe_b64encode(n.to_bytes((n.bit_length() + 7) // 8, "big")).rstrip(b"=").decode()

    jwk = {"kty": "RSA", "kid": "demo", "alg": "RS256", "n": uint(numbers.n), "e": uint(numbers.e)}
    apply("poc-gateway", "ConfigMap", "shedding-jwks", data={"jwks": json.dumps({"keys": [jwk]})})


if __name__ == "__main__":
    os.umask(0o077)
    prepare_volumes()
    if os.environ.get("POC_LIMITS") == "true":
        valkey_credentials()
    initialize()
    os.execl("/bin/sh", "sh", "/poc/bootstrap/policies.sh")
