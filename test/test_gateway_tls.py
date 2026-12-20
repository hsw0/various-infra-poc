import base64
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import serialization
import yaml

from bootstrap import __main__ as bootstrap
from scripts.k8s import engine, manifests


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
        consumers = {}
        for name in manifests.WORKLOAD_FILES:
            for vol in manifests.template(name)["spec"]["template"]["spec"]["volumes"]:
                if vol.get("secret", {}).get("secretName") == cert["spec"]["secretName"]:
                    consumers[name] = vol["secret"]
        self.assertEqual(set(consumers), {"ad"})
        self.assertEqual(consumers["ad"]["defaultMode"], 0o600)
        self.assertEqual({item["key"] for item in consumers["ad"]["items"]}, {"tls.crt", "tls.key"})

    def test_only_the_public_root_is_published(self):
        pem = b"-----BEGIN CERTIFICATE-----\nY2E=\n-----END CERTIFICATE-----\n"
        with (
            patch.object(engine, "apply_bytes"),
            patch.object(engine, "run"),
            patch.object(engine, "output", return_value=base64.b64encode(pem)) as get,
            patch.object(engine, "apply") as publish,
        ):
            engine.install_ca("cert-manager/config/ca.yaml", "poc-ca", "gateway")
            self.assertEqual(get.call_args.args[0][-1], r"jsonpath={.data.tls\.crt}")
            (bundle,) = publish.call_args.args[0]
            self.assertEqual(bundle["apiVersion"], "certificates.k8s.io/v1")
            self.assertEqual(bundle["kind"], "ClusterTrustBundle")
            self.assertEqual(bundle["metadata"], {"name": "gateway"})
            self.assertEqual(bundle["spec"], {"trustBundle": pem.decode()})
            for invalid in (b"invalid", pem + b"extra", pem + pem):
                get.return_value = base64.b64encode(invalid)
                with self.assertRaises(ValueError):
                    engine.install_ca("cert-manager/config/ca.yaml", "poc-ca", "gateway")
            publish.assert_called_once()

    def test_projected_trust_has_only_the_certificates_each_app_needs(self):
        directory_apps = {"keycloak", "grouper-web", "grouper-worker"}
        for name in {"backstage", "aspire-dashboard", "tests", "toolbox", "scim-server-ui-spring", "ad"} | directory_apps:
            spec = manifests.template(name)["spec"]["template"]["spec"]
            volumes = {v["name"]: v for v in spec["volumes"]}
            sources = volumes["trust"]["projected"]["sources"]
            expected = {"ad-dc"} if name == "ad" else {"gateway"}
            if name in directory_apps or name == "toolbox":
                expected.add("ad-dc")
            anchors = [s["clusterTrustBundle"] for s in sources if "clusterTrustBundle" in s]
            self.assertEqual({a["name"] for a in anchors}, expected)
            for anchor in anchors:
                self.assertEqual(anchor["path"], anchor["name"] + ".pem")
                self.assertEqual(bool(anchor.get("optional")), name == "toolbox")
            configs = [s["configMap"]["name"] for s in sources if "configMap" in s]
            self.assertEqual(configs, ["mailpit"] if name in directory_apps else [])
            container = spec["containers"][0]
            if name == "scim-server-ui-spring":
                (init,) = spec["initContainers"]
                self.assertEqual(init["image"], container["image"])
                self.assertEqual(volumes["truststore"]["emptyDir"], {"medium": "Memory"})
                self.assertIn("PKCS12", init["args"])
                self.assertIn("/tmp/localhost.p12", init["args"])
                mounts = {m["name"]: m for m in container["volumeMounts"]}
                self.assertTrue(mounts["truststore"]["readOnly"])
                container = init
            mount = next(m for m in container["volumeMounts"] if m["name"] == "trust")
            self.assertTrue(mount["readOnly"])
            self.assertEqual(mount["mountPath"], "/run/configmaps/trust")
            self.assertNotIn("subPath", mount)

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
