"""Prepare shared volumes, local identities and the kcp workspace."""
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID
import yaml

GATEWAY = Path("/resources")
CLIENT = Path("/client")
MANIFESTS = GATEWAY / "credentials"
PEM = serialization.Encoding.PEM


def prepare_volumes():
    # A read-only consumer may have mounted an empty volume first.
    runtime = Path("/var/lib/poc/kube")
    runtime.mkdir(exist_ok=True)
    volumes = (Path("/var/lib/kcp"), GATEWAY, CLIENT, Path("/run/secrets"), runtime,
               Path("/extension"), Path("/extension-keys"), Path("/metrics"), Path("/valkey"))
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
    # The Valkey image drops supplementary groups. Only the hashed ACL is public.
    server.chmod(0o711)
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
    pending.chmod(0o644)
    pending.replace(server / "users.acl")


def secret(name, **data):
    return {"apiVersion": "v1", "kind": "Secret", "metadata": {"namespace": "poc", "name": name},
            "data": {k: base64.b64encode(v).decode() for k, v in data.items()}}


def config_map(name, key, value):
    return {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"namespace": "poc", "name": name},
            "data": {key: value}}


def private_pem(key):
    return key.private_bytes(PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def issue_tls(host):
    now = datetime.now(timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP384R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"PoC CA for {host}")])

    def issue(key, *hosts):
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hosts[0])]) if hosts else ca_name
        cert = (x509.CertificateBuilder().issuer_name(ca_name).subject_name(subject)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=30))
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), False)
                .add_extension(x509.BasicConstraints(ca=not hosts, path_length=None if hosts else 0), True))
        if hosts:
            cert = cert.add_extension(x509.SubjectAlternativeName([x509.DNSName(h) for h in hosts]), False)
        else:
            cert = cert.add_extension(x509.KeyUsage(
                digital_signature=False, content_commitment=False, key_encipherment=False,
                data_encipherment=False, key_agreement=False, key_cert_sign=True,
                crl_sign=True, encipher_only=False, decipher_only=False,
            ), critical=True)
        return cert.sign(ca_key, hashes.SHA384())

    ca = issue(ca_key)
    key = ec.generate_private_key(ec.SECP384R1())
    return ca, key, issue(key, host)


def save(path, resource):
    pending = path.with_suffix(".tmp")
    pending.write_text(yaml.safe_dump(resource))
    pending.replace(path)


def gateway_tls(renew):
    gateway = MANIFESTS / "gateway.yaml"
    ca_file = GATEWAY / "ca.pem"
    if not renew:
        try:
            data = yaml.safe_load(gateway.read_bytes())["data"]
            cert = x509.load_pem_x509_certificate(base64.b64decode(data["tls.crt"]))
            key = serialization.load_pem_private_key(base64.b64decode(data["tls.key"]), password=None)
            ca = x509.load_pem_x509_certificate(ca_file.read_bytes())
            cert.verify_directly_issued_by(ca)
            if cert.public_key() == key.public_key():
                return
        except (FileNotFoundError, InvalidSignature, KeyError, TypeError, ValueError, yaml.YAMLError):
            # An interrupted renewal can leave the new CA next to the old Secret.
            pass
    ca, key, cert = issue_tls("*.poc.localhost")
    pending = GATEWAY / "ca.pem.tmp"
    pending.write_bytes(ca.public_bytes(PEM))
    pending.replace(ca_file)
    pair = {"tls.crt": cert.public_bytes(PEM), "tls.key": private_pem(key)}
    save(gateway, {**secret("cert-1", **pair), "type": "kubernetes.io/tls"})


def initialize():
    renew = os.environ.get("RENEW_POC_KEYS") == "1"
    MANIFESTS.mkdir(exist_ok=True)
    gateway_tls(renew)
    # Only this subdirectory is mounted by Aspire and the tests.
    public = GATEWAY / "public"
    public.mkdir(exist_ok=True)
    public.chmod(0o750)
    (public / "ca.pem").write_bytes((GATEWAY / "ca.pem").read_bytes())
    (public / "ca.pem").chmod(0o640)
    # kcp only needs the public trust anchor, never the gateway's private keys.
    anchor = Path("/var/lib/kcp/gateway-ca.pem")
    pending = anchor.with_suffix(".tmp")
    pending.write_bytes((public / "ca.pem").read_bytes())
    pending.replace(anchor)

    save(MANIFESTS / "idp.yaml", config_map("local-idp-ca", "ca.crt", (public / "ca.pem").read_bytes()))

    client = MANIFESTS / "client.yaml"
    if renew or not client.exists():
        save(client, secret("local-oidc-client", **{"client-secret": secrets.token_urlsafe(24).encode()}))

    headlamp = MANIFESTS / "headlamp.yaml"
    if renew or not headlamp.exists():
        save(headlamp, secret("headlamp-oidc-client", **{"client-secret": secrets.token_urlsafe(24).encode()}))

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
    os.execl("/bin/sh", "sh", "/poc/bootstrap/kcp.sh")
