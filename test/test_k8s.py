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


class NativeResources(unittest.TestCase):
    def test_manifests_have_unique_identities_and_no_generated_objects(self):
        keys = set()
        for path in ROOT.glob("*/config/**/*.y*ml"):
            for doc in yaml.safe_load_all(path.read_bytes()):
                if not doc or "kind" not in doc:
                    continue
                for obj in doc["items"] if doc["kind"] == "List" else [doc]:
                    self.assertNotIn(obj["kind"], {"Secret", "EndpointSlice"}, path)
                    if "metadata" not in obj:
                        continue
                    meta = obj["metadata"]
                    key = obj["kind"], meta.get("namespace"), meta["name"]
                    self.assertNotIn(key, keys, path)
                    keys.add(key)
        self.assertEqual(upstream.CRDS, ("gateway-api-crds", "envoy-gateway-crds", "cert-manager-crds"))
        self.assertNotIn(("Deployment", "poc-gateway", "envoy"), keys)
        self.assertNotIn(("Deployment", upstream.EG_NAMESPACE, "rls"), keys)
        self.assertIn(("APIService", None, "v1beta1.metrics.k8s.io"), keys)


class KubernetesLab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        image = manifests.values_file("rls")["global"]["images"]["ratelimit"]["image"]
        cls.lab = {"images": {"rls": image}}
        cls.charts = {}
        for name in upstream.CHARTS:
            rendered = helm_resources(name, manifests.chart_values(name, cls.lab))
            cls.charts[name] = {(o["kind"], o["metadata"]["name"]): o for o in rendered}

    def test_api_and_network_boundaries(self):
        access = [obj for path in ROOT.glob("*/config/**/access.y*ml") for obj in yaml.safe_load_all(path.read_bytes())]
        viewer = next(o for o in access if o["kind"] == "ClusterRole" and o["metadata"]["name"] == "poc-headlamp-view")
        for rule in viewer["rules"]:
            self.assertTrue(set(rule["verbs"]) <= {"get", "list", "watch"})
            self.assertNotIn("*", rule["apiGroups"])
            if "" in rule["apiGroups"]:
                self.assertNotIn("*", rule["resources"])
                self.assertFalse({r for r in rule["resources"] if "/" in r and r != "pods/log"})

    def test_real_endpoints_and_authenticated_metrics(self):
        resources = yaml.safe_load((ROOT / "mock-metrics/config/origins.yaml").read_bytes())
        service, *pods = resources["items"]
        self.assertEqual(service["spec"]["ports"], [{"name": "http", "port": 80}])
        self.assertCountEqual([p["metadata"]["name"] for p in pods], ["origin-a", "origin-b"])
        httpbun = yaml.safe_load((ROOT / "httpbun/config/deployment.yaml").read_bytes())
        for pod in pods:
            self.assertTrue(service["spec"]["selector"].items() <= pod["metadata"]["labels"].items())
            self.assertEqual(pod["spec"]["containers"][0]["name"], "app")
            self.assertEqual(pod["spec"]["containers"][0]["image"], httpbun["spec"]["template"]["spec"]["containers"][0]["image"])
        self.assertEqual([p["metadata"]["annotations"]["poc.localhost/cpu-budget"] for p in pods], ["500m", "1"])
        api = yaml.safe_load((ROOT / "mock-metrics/config/api.yaml").read_bytes())
        self.assertEqual(api["metadata"]["annotations"]["cert-manager.io/inject-ca-from"], "mock-metrics/mock-metrics")
        self.assertNotIn("caBundle", api["spec"])
        self.assertNotIn("insecureSkipTLSVerify", api["spec"])

    def test_controller_and_gateway_use_separate_namespaces(self):
        ns = "envoygateway-system"
        chart = self.charts["envoy-gateway"].values()
        for obj in chart:
            if not obj["kind"].startswith("Cluster"):
                self.assertEqual(obj["metadata"].get("namespace", ns), ns)
        self.assertTrue(
            any(
                "tokenreviews" in rule["resources"] and "create" in rule["verbs"]
                for obj in chart
                if obj["kind"] == "ClusterRole"
                for rule in obj["rules"]
            )
        )
        system = ROOT / "gateway/config/infrastructure/system.yml"
        gateway_class, proxy = (o for o in yaml.safe_load_all(system.read_bytes()) if o)
        ref = gateway_class["spec"]["parametersRef"]
        self.assertEqual(ref["namespace"], ns)
        self.assertEqual(ref["name"], proxy["metadata"]["name"])
        self.assertEqual(proxy["metadata"]["namespace"], ns)
        self.assertIs(proxy["spec"]["mergeGateways"], False)
        deploy = proxy["spec"]["provider"]["kubernetes"]["envoyDeployment"]
        self.assertEqual(deploy["container"]["securityContext"], {"readOnlyRootFilesystem": True})
        self.assertNotIn("labels", deploy["pod"])
        self.assertEqual(
            deploy["pod"]["securityContext"]["sysctls"], [{"name": "net.ipv4.ip_unprivileged_port_start", "value": "1"}]
        )
        _, grant = yaml.safe_load_all((ROOT / "aspire/config/reference-grant.yaml").read_bytes())
        self.assertIn({"group": "gateway.envoyproxy.io", "kind": "EnvoyProxy", "namespace": ns}, grant["spec"]["from"])
        self.assertEqual(grant["metadata"]["namespace"], "observability")
        otlp = yaml.safe_load((ROOT / "aspire/config/otlp.yaml").read_bytes())
        self.assertEqual(grant["spec"]["to"][0]["name"], otlp["metadata"]["name"])
        self.assertEqual(otlp["metadata"]["namespace"], grant["metadata"]["namespace"])
        self.assertEqual(otlp["spec"]["endpoints"][0]["fqdn"], {
            "hostname": "otel-collector.observability.svc.cluster.local", "port": 4317,
        })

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

    def test_headlamp_chart_uses_user_identity(self):
        chart = self.charts["headlamp"]
        self.assertFalse({"ClusterRoleBinding", "Secret"} & {kind for kind, _ in chart})
        pod = self.pod_spec("headlamp")
        container = pod["containers"][0]
        self.assertIn("-in-cluster-context-name=this", container["args"])
        self.assertIn("-oidc-ca-file=/run/configmaps/trust/gateway.pem", container["args"])
        for flag in ("-unsafe-use-service-account-token", "-proxy-auth", "-oidc-client-secret"):
            self.assertNotIn(flag, " ".join(container["args"]))
        projections = [s for v in pod["volumes"] for s in v.get("projected", {}).get("sources", [])]
        self.assertEqual([s["serviceAccountToken"]["audience"] for s in projections if "serviceAccountToken" in s], ["headlamp"])
        self.assertIn({"clusterTrustBundle": {"name": "gateway", "path": "gateway.pem"}}, projections)

    def test_official_charts_use_native_selectors_and_manual_metrics(self):
        for name in upstream.APP_CHARTS:
            docs = self.charts[name]
            dep = docs["Deployment", name]
            self.assertEqual(dep["metadata"]["labels"][manifests.MANAGED_BY], "Helm")
            if name in {"envoy-gateway", "valkey"}:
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
