"""Check native Kubernetes resources, official Helm charts and their runtime bindings."""

import subprocess
import unittest
from pathlib import Path

import yaml

from scripts.k8s import manifests, upstream

ROOT = Path(__file__).resolve().parents[1]


def helm_resources(name, values):
    content = subprocess.check_output(
        [
            upstream.helm(),
            "template",
            name,
            upstream.chart(name),
            "--namespace",
            upstream.CHARTS[name],
            "--skip-tests",
            "--skip-crds",
            *upstream.chart_flags(name),
            "--values",
            "-",
        ],
        input=yaml.safe_dump(values).encode(),
        env=upstream.helm_env(),
    )
    return [obj for obj in yaml.safe_load_all(content) if obj]


class KubernetesLab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        image = manifests.values_file("rls")["global"]["images"]["ratelimit"]["image"]
        cls.lab = {"images": {"rls": image}}
        cls.charts = {}
        for name in upstream.CHARTS:
            rendered = helm_resources(name, manifests.chart_values(name, cls.lab))
            cls.charts[name] = {(o["kind"], o["metadata"]["name"]): o for o in rendered}

    def test_cert_manager_chart_keeps_metrics_and_separate_crds(self):
        chart = self.charts["cert-manager"]
        self.assertNotIn("CustomResourceDefinition", {kind for kind, _ in chart})
        for name in ("cert-manager", "cert-manager-webhook", "cert-manager-cainjector"):
            pod = chart["Deployment", name]["spec"]["template"]
            self.assertFalse(any(k.startswith("prometheus.io/") for k in (pod["metadata"].get("annotations") or {})))
            container = pod["spec"]["containers"][0]
            self.assertIn(9402, [p["containerPort"] for p in container["ports"]])
            self.assertNotIn("--metrics-listen-address=0", container["args"])
            self.assertRegex(container["image"], r"@sha256:[a-f0-9]{64}$")
        hook = chart["Job", "cert-manager-startupapicheck"]
        self.assertEqual(hook["metadata"]["annotations"]["helm.sh/hook"], "post-install,post-upgrade")

    def test_official_charts_use_native_selectors_and_manual_metrics(self):
        for name in upstream.APP_CHARTS:
            docs = self.charts[name]
            dep = docs["Deployment", name]
            self.assertEqual(dep["metadata"]["labels"][manifests.MANAGED_BY], "Helm")
            self.assertEqual(dep["spec"]["strategy"]["type"], "Recreate")
            metadata = dep["spec"]["template"]["metadata"]
            self.assertFalse({"app", manifests.MANAGED_BY} & metadata["labels"].keys())
            self.assertFalse(any(k.startswith("prometheus.io/") for k in metadata.get("annotations", {})))
            svc = docs["Service", name]
            self.assertTrue(svc["spec"]["selector"].items() <= metadata["labels"].items())
            self.assertFalse(any(kind == "CustomResourceDefinition" for kind, _ in docs))
        gateway = self.charts["envoy-gateway"]
        self.assertIn(19001, [p["port"] for p in gateway["Service", "envoy-gateway"]["spec"]["ports"]])
        settings = yaml.safe_load(gateway["ConfigMap", "envoy-gateway-config"]["data"]["envoy-gateway.yaml"])
        self.assertFalse(settings.get("telemetry", {}).get("metrics", {}).get("prometheus", {}).get("disable"))
        rls = settings["provider"]["kubernetes"]["rateLimitDeployment"]
        annotations = rls["patch"]["value"]["spec"]["template"]["metadata"]["annotations"]
        self.assertIsNone(annotations["prometheus.io/scrape"])
        self.assertFalse(manifests.values_file("envoy-gateway")["crds"]["enabled"])
        self.assertNotIn("deploymentStrategy", manifests.values_file("valkey"))
        self.assertNotIn("extensionManager", manifests.chart_values("envoy-gateway", None)["config"]["envoyGateway"])
