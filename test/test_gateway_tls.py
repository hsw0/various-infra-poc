import base64
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import serialization
import yaml

from bootstrap import __main__ as bootstrap


ROOT = Path(__file__).resolve().parents[1]


class GatewayTLS(unittest.TestCase):
    def test_gateway_and_metering_use_the_private_ca(self):
        issuer, root, ca = yaml.safe_load_all((ROOT / "cert-manager/config/ca.yaml").read_bytes())
        self.assertEqual(issuer["spec"], {"selfSigned": {}})
        self.assertEqual(issuer["metadata"]["namespace"], "cert-manager")
        self.assertEqual(root["metadata"]["namespace"], "cert-manager")
        self.assertTrue(root["spec"]["isCA"])
        self.assertEqual(root["spec"]["issuerRef"], {"name": issuer["metadata"]["name"], "kind": "Issuer"})
        self.assertEqual(ca["kind"], "ClusterIssuer")
        self.assertEqual(ca["spec"]["ca"]["secretName"], root["spec"]["secretName"])
        for filename, namespace, secret, host in [
            ("gateway/config/infrastructure/certificate.yml", "poc-gateway", "cert-1", "*.poc.localhost"),
            ("mock-metrics/config/certificate.yaml", "mock-metrics", "mock-metrics-tls", "mock-metrics.mock-metrics.svc"),
        ]:
            cert = yaml.safe_load((ROOT / filename).read_bytes())
            self.assertEqual(cert["kind"], "Certificate")
            self.assertEqual(cert["metadata"]["namespace"], namespace)
            spec = cert["spec"]
            self.assertEqual(spec["issuerRef"], {"name": ca["metadata"]["name"], "kind": "ClusterIssuer"})
            self.assertIn(host, spec["dnsNames"])
            self.assertEqual(spec["secretName"], secret)
            self.assertEqual(spec["privateKey"]["rotationPolicy"], "Always")
            self.assertIn("server auth", spec["usages"])
            self.assertNotIn("isCA", spec)

    def test_ad_uses_a_separate_ca_and_only_the_dc_receives_its_leaf_key(self):
        root, issuer = yaml.safe_load_all((ROOT / "ad/config/issuer.yaml").read_bytes())
        self.assertEqual(root["metadata"]["namespace"], "cert-manager")
        self.assertEqual(root["spec"]["issuerRef"], {"name": "poc-selfsigned", "kind": "Issuer"})
        self.assertTrue(root["spec"]["isCA"])
        self.assertEqual(issuer["spec"]["ca"]["secretName"], root["spec"]["secretName"])
        cert = yaml.safe_load((ROOT / "ad/config/certificate.yaml").read_bytes())
        self.assertIn("dc.directory.poc.test", cert["spec"]["dnsNames"])
        self.assertEqual(cert["spec"]["issuerRef"], {"name": issuer["metadata"]["name"], "kind": "ClusterIssuer"})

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
