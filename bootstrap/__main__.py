"""Prepare shared volumes, local identities and policies for the node."""

import base64
import hashlib
import json
import os
import secrets
from pathlib import Path

import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

GATEWAY = Path("/resources")
CLIENT = Path("/client")
MANIFESTS = GATEWAY / "credentials"
PEM = serialization.Encoding.PEM


def prepare_volumes():
    # A read-only consumer may have mounted an empty volume first.
    runtime = Path("/var/lib/poc/kube")
    runtime.mkdir(exist_ok=True)
    volumes = (GATEWAY, CLIENT, Path("/run/secrets"), runtime, Path("/eg-extension"), Path("/metrics"), Path("/valkey"))
    for path in volumes:
        os.chown(path, 10001, 10001)
    os.setgroups([])
    os.setgid(10001)
    os.setuid(10001)
    for path in volumes:
        path.chmod(0o750)


def valkey_credentials():
    server = Path("/valkey")
    client = Path("/run/secrets")
    # Only RLS receives the two runtime credentials. Valkey gets a separate Secret with the hashed ACL.
    rules = ["user default reset on nopass +ping"]
    for user, path, permissions in (
        ("rls", client / "redis-auth", "~poc:rls:* +ping +get +incrby +expire"),
        ("quota", client / "quota", "~poc:quota:* +ping +evalsha +eval +get +set +time"),
        ("fault", server / "fault", "+client|pause"),
        ("admin", Path("/var/lib/poc/kube/valkey-admin"), "~* &* +@all"),
    ):
        prefix = "rls:" if user == "rls" else ""
        if not path.exists():
            tmp = path.with_suffix(".tmp")
            tmp.write_text(prefix + secrets.token_urlsafe(32))
            tmp.replace(path)
        value = path.read_text().strip()
        password = value.removeprefix(prefix)
        if not value.startswith(prefix) or not password:
            raise ValueError(f"invalid Valkey credential: {path}")
        digest = hashlib.sha256(password.encode()).hexdigest()
        rules.append(f"user {user} on #{digest} {permissions}")
    pending = server / "users.tmp"
    pending.write_text("\n".join(rules) + "\n")
    pending.replace(server / "users.acl")


def secret(name, **data):
    return {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"namespace": "poc-gateway", "name": name},
        "data": {k: base64.b64encode(v).decode() for k, v in data.items()},
    }


def config_map(name, key, value):
    return {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"namespace": "poc-gateway", "name": name},
        "data": {key: value},
    }


def private_pem(key):
    return key.private_bytes(PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def save(path, resource):
    pending = path.with_suffix(".tmp")
    pending.write_text(yaml.safe_dump(resource))
    pending.replace(path)


def oidc_secret(name):
    path = MANIFESTS / f"{name}.yaml"
    if os.environ.get("RENEW_POC_KEYS") == "1" or not path.exists():
        prefix = "local" if name == "client" else name
        save(path, secret(f"{prefix}-oidc-client", **{"client-secret": secrets.token_urlsafe(24).encode()}))


def initialize():
    renew = os.environ.get("RENEW_POC_KEYS") == "1"
    MANIFESTS.mkdir(exist_ok=True)
    if os.environ.get("POC_LIMITS") == "true":
        (CLIENT / "api.crt").write_bytes(Path("/var/run/secrets/kubernetes.io/serviceaccount/ca.crt").read_bytes())

    gateway_ca = Path("/run/configmaps/trust/gateway.pem").read_bytes()
    if not gateway_ca:
        raise ValueError("The gateway ClusterTrustBundle is not projected")
    save(MANIFESTS / "idp.yaml", config_map("local-idp-ca", "ca.crt", gateway_ca))

    oidc_secret("client")

    jwks = MANIFESTS / "jwks.yaml"
    if renew or not jwks.exists() or not (CLIENT / "jwt.pem").exists():
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        (CLIENT / "jwt.pem").write_bytes(private_pem(key))
        numbers = key.public_key().public_numbers()

        def uint(n):
            return base64.urlsafe_b64encode(n.to_bytes((n.bit_length() + 7) // 8, "big")).rstrip(b"=").decode()

        jwk = {"kty": "RSA", "kid": "demo", "alg": "RS256", "n": uint(numbers.n), "e": uint(numbers.e)}
        save(jwks, config_map("shedding-jwks", "jwks", json.dumps({"keys": [jwk]}).encode()))


if __name__ == "__main__":
    os.umask(0o077)
    prepare_volumes()
    valkey_credentials()
    initialize()
    os.execl("/bin/sh", "sh", "/poc/bootstrap/policies.sh")
