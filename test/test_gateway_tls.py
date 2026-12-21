import base64
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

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

    def test_toolbox_waits_for_the_ca_bundles_in_the_selected_target(self):
        for target, required in [("toolbox", set()), ("core", {"gateway"}), ("ad", {"gateway", "ad-dc"})]:
            lab = {"images": manifests.image_refs(target), "aliases": []}
            deployment = manifests.workload("toolbox", lab, ROOT, credentials={})[-1]
            volumes = deployment["spec"]["template"]["spec"]["volumes"]
            trust = next(v for v in volumes if v["name"] == "trust")
            anchors = [s["clusterTrustBundle"] for s in trust["projected"]["sources"]]
            self.assertEqual({a["name"] for a in anchors if not a.get("optional")}, required)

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
