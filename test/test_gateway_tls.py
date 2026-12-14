import base64
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import serialization
import yaml

from bootstrap import __main__ as bootstrap


class GatewayTLS(unittest.TestCase):
    def test_interrupted_renewal(self):
        with TemporaryDirectory() as tmp, patch.multiple(bootstrap, GATEWAY=Path(tmp), MANIFESTS=Path(tmp)):
            ca = Path(tmp, "ca.pem")
            secret = Path(tmp, "gateway.yaml")
            bootstrap.gateway_tls(False)
            old_ca = ca.read_bytes()
            with patch.object(bootstrap, "save", side_effect=InterruptedError), self.assertRaises(InterruptedError):
                bootstrap.gateway_tls(True)
            self.assertNotEqual(old_ca, ca.read_bytes())
            bootstrap.gateway_tls(False)
            data = yaml.safe_load(secret.read_bytes())["data"]
            cert = x509.load_pem_x509_certificate(base64.b64decode(data["tls.crt"]))
            cert.verify_directly_issued_by(x509.load_pem_x509_certificate(ca.read_bytes()))
            key = serialization.load_pem_private_key(base64.b64decode(data["tls.key"]), password=None)
            self.assertEqual(cert.public_key(), key.public_key())
            recovered = ca.read_bytes(), secret.read_bytes()
            bootstrap.gateway_tls(False)
            self.assertEqual(recovered, (ca.read_bytes(), secret.read_bytes()))
