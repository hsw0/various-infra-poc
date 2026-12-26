"""Check native Kubernetes resources, official Helm charts and their runtime bindings."""

import io
import json
import os
import subprocess
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from string import Template
from unittest.mock import patch

import yaml

from scripts.export_config import snapshot
from scripts.k8s import engine, flux, images, manifests, plan, upstream
from scripts.k3s.build import build
from scripts.k8s.manifests import GROUPS, image_refs, services, workload

ROOT = Path(__file__).resolve().parents[1]
ALIASES = manifests.host_aliases({
    ("poc-gateway", "gateway"): "192.0.2.1", ("ad", "ad"): "192.0.2.2", ("toolbox", "toolbox"): "192.0.2.3",
})


def applied(files, filename="resources", *, group=None):
    if group is None:
        group, = (Path(p).stem for p in files if p.startswith("sync/"))
    spec = json.loads(files[f"sync/{group}.yaml"])["spec"]
    variables = spec.get("postBuild", {}).get("substitute", {})
    raw = files[f"{flux.directory(group)}/{filename}.yaml"]
    return list(yaml.safe_load_all(Template(raw.decode()).safe_substitute(variables)))


def release_values(name, lab):
    release, = (o for o in applied(flux.release(name, lab), name) if o["kind"] == "HelmRelease")
    return release["spec"]["values"]


def helm_resources(name, lab):
    resources = applied(flux.release(name, lab), name)
    release, = (o for o in resources if o["kind"] == "HelmRelease")
    spec = release["spec"]
    with tempfile.TemporaryDirectory() as tmp:
        args = [upstream.helm(), "template", name, upstream.fetch(name), "--namespace", upstream.CHARTS[name],
                "--skip-tests", "--skip-crds"]
        for source in spec.get("valuesFrom", []):
            obj, = (o for o in resources if (o["kind"], o["metadata"]["name"]) == (source["kind"], source["name"]))
            path = Path(tmp) / source["name"]
            path.write_text(obj["data"][source.get("valuesKey", "values.yaml")])
            args.extend(["--values", path])
        content = subprocess.check_output([*args, "--values", "-"], input=yaml.safe_dump(spec["values"]).encode(),
                                          env=upstream.helm_env())
    return [obj for obj in yaml.safe_load_all(content) if obj]


class NativeResources(unittest.TestCase):
    def test_openbao_chart_renders_vault_names(self):
        target = "openbao"
        namespace = "vault"
        self.assertIn("vault", GROUPS[target])
        self.assertEqual(manifests.NAMESPACES["vault"], namespace)
        chart = helm_resources("vault", {"aliases": ALIASES})
        server = next(obj for obj in chart if obj["kind"] == "StatefulSet")
        service = next(obj for obj in chart if obj["kind"] == "Service" and obj["metadata"]["name"] == "vault")
        self.assertEqual(server["metadata"]["name"], "vault")
        https = next(p for p in service["spec"]["ports"] if p["name"] == "https")
        self.assertEqual((https["port"], https["targetPort"]), (443, 8200))
        self.assertEqual(server["metadata"]["labels"]["app.kubernetes.io/instance"], "vault")
        labels = server["spec"]["template"]["metadata"]["labels"]
        for key, value in service["spec"]["selector"].items():
            self.assertEqual(labels[key], value)
        cert = yaml.safe_load((ROOT / "vault/config/certificate.yaml").read_bytes())
        _, tls = yaml.safe_load_all((ROOT / "vault/config/route.yaml").read_bytes())
        self.assertIn(tls["spec"]["validation"]["hostname"], cert["spec"]["dnsNames"])
        pod = server["spec"]["template"]["spec"]
        installer, = pod["initContainers"]
        self.assertIn("quay.io/openbao/openbao:", installer["image"])
        self.assertEqual(installer["image"], pod["containers"][0]["image"])
        config = next(o for o in chart if o["kind"] == "ConfigMap" and o["metadata"]["name"] == "vault-config")
        hcl = config["data"]["extraconfig-from-values.hcl"]
        volumes = {v["name"]: v["image"]["reference"] for v in pod["volumes"] if "image" in v}
        self.assertEqual(len(volumes), hcl.count('plugin "'))
        for name, image in volumes.items():
            self.assertIn({"name": name, "mountPath": "/sources/" + name, "readOnly": True}, installer["volumeMounts"])
            ref, digest = image.split("@")
            self.assertRegex(digest, r"^sha256:[0-9a-f]{64}$")
            binary, version = ref.split("/")[-1].split(":")
            self.assertIn(f'command = "{binary}"\n  version = "{version}"', hcl)

    def test_rabbitmq_event_topology_uses_the_named_vhost(self):
        rabbitmq = ROOT / "rabbitmq/config"
        cluster = yaml.safe_load((rabbitmq / "cluster.yaml").read_bytes())
        self.assertIn("default_vhost = world", cluster["spec"]["rabbitmq"]["additionalConfig"].splitlines())
        vhost = yaml.safe_load((rabbitmq / "vhost.yaml").read_bytes())
        self.assertEqual(vhost["metadata"]["name"], "world")
        self.assertEqual(vhost["spec"]["name"], "world")
        for directory in (rabbitmq, ROOT / "knative/config"):
            for path in directory.glob("*.yaml"):
                for obj in yaml.safe_load_all(path.read_bytes()):
                    if not obj or "spec" not in obj:
                        continue
                    spec = obj["spec"]
                    if obj["kind"] == "RabbitmqSource":
                        self.assertEqual(spec["rabbitmqClusterReference"],
                                         {"namespace": obj["metadata"]["namespace"],
                                          "connectionSecret": {"name": obj["metadata"]["name"] + "-consumer"}})
                        spec = spec["rabbitmqResourcesConfig"]
                        self.assertTrue(spec["predeclared"])
                    elif obj["kind"] not in {"Binding", "Exchange", "Permission", "Queue"}:
                        continue
                    self.assertEqual(spec["vhost"], "world", obj["metadata"])
        grouper = ROOT / "grouper/mounts/events/grouper.client.properties"
        self.assertIn("grouper.messaging.system.rabbitmq.virtualhost = world", grouper.read_text().splitlines())

    def test_each_consumer_can_only_read_its_own_queue(self):
        files = plan.messaging({"target": "all", "aliases": ALIASES, "subscriptions": manifests.subscriptions("all")})
        for stream in ("slack", "portal", "memberships"):
            group = f"rabbitmq-{stream}"
            spec = json.loads(files[f"sync/{group}.yaml"])["spec"]
            self.assertFalse(spec["prune"])
            queue = f"grouper-{stream}"
            folder = flux.directory(group)
            paths = yaml.safe_load(files[folder + "/kustomization.yaml"])["resources"]
            raw = b"\n---\n".join(files[f"{folder}/{p}"] for p in paths)
            rendered = Template(raw.decode()).safe_substitute(spec["postBuild"]["substitute"])
            resources = {(o["kind"], o["metadata"]["name"]): o["spec"] for o in yaml.safe_load_all(rendered)}
            consumer = queue + "-consumer"
            self.assertEqual(resources["User", consumer]["importCredentialsSecret"]["name"], consumer)
            self.assertEqual(resources["Permission", consumer]["permissions"],
                             {"configure": "^$", "write": "^$", "read": f"^{queue}$"})
            self.assertEqual(resources["Binding", queue]["destination"], queue)
            if stream != "memberships":
                self.assertEqual(resources["Queue", queue]["arguments"]["x-dead-letter-routing-key"], queue + "-failed")
                self.assertIn(("Queue", queue + "-failed"), resources)

    def test_service_containers_have_three_probes_and_one_second_startup(self):
        for name in manifests.TEMPLATES.keys() - {"tests"}:
            for container in manifests.TEMPLATES[name]["spec"]["template"]["spec"]["containers"]:
                with self.subTest(workload=name, container=container["name"]):
                    for key in ("startupProbe", "livenessProbe", "readinessProbe"):
                        self.assertIn(key, container)
                    self.assertEqual(container["startupProbe"]["periodSeconds"], 1)

    def test_grouper_ddl_metadata_uses_the_database_schema(self):
        mounts = ROOT / "grouper/mounts"
        schema = (mounts / "postgres/init.sql").read_text()
        properties = (mounts / "connections/grouper.properties").read_text().splitlines()
        self.assertIn("CREATE SCHEMA IF NOT EXISTS grouper AUTHORIZATION svc_grouper;", schema)
        self.assertIn("ddlutils.schema = grouper", properties)

    def test_grouper_schedules_slack_only_with_the_relay(self):
        mounts = ROOT / "grouper/mounts"
        jobs = ROOT / "grouper/image/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes"
        self.assertNotIn("changeLog.consumer.slack.", (jobs / "grouper-portal-jobs.properties").read_text())
        for target in ("scim", "grouper", "backstage", "knative", "all"):
            with self.subTest(target=target):
                lab = {"target": target, "images": image_refs(target), "aliases": ALIASES,
                       "subscriptions": manifests.subscriptions(target)}
                worker = workload("grouper-worker", lab)["spec"]["template"]["spec"]["containers"][0]
                loader = next(m for m in worker["volumeMounts"] if m["mountPath"].endswith("/grouper-loader.properties"))
                directory = "events" if loader["name"] == "grouper-events" else "connections"
                config = (mounts / directory / loader["subPath"]).read_text()
                if "file:/run/configmaps/grouper/slack-loader.properties" in config:
                    config += (mounts / "connections/slack-loader.properties").read_text()
                self.assertIn("classpath:grouper-portal-jobs.properties", config)
                self.assertEqual("changeLog.consumer.slack.class" in config, "relay" in GROUPS[target])
                self.assertEqual("changeLog.consumer.rabbitmq.class" in config, target in {"knative", "all"})
                secrets = {s["secretRef"]["name"] for s in worker["envFrom"] if "secretRef" in s}
                expected = {"grouper-env"}
                if "relay" in GROUPS[target]:
                    expected.update({"grouper-events-user-credentials", "notification-publisher"})
                self.assertEqual(secrets, expected)

    def test_grouper_http_probes_check_only_required_dependencies(self):
        for name, readiness_type in (("grouper-web", "db"), ("grouper-worker", "trivial")):
            with self.subTest(workload=name):
                spec = manifests.TEMPLATES[name]["spec"]
                self.assertGreater(spec["progressDeadlineSeconds"], 600)
                container, = spec["template"]["spec"]["containers"]
                self.assertEqual(container["startupProbe"]["httpGet"]["path"], "/grouper/status?diagnosticType=db")
                self.assertEqual(container["livenessProbe"]["httpGet"]["path"], "/grouper/status?diagnosticType=trivial")
                self.assertEqual(container["readinessProbe"]["httpGet"]["path"],
                                 f"/grouper/status?diagnosticType={readiness_type}")

    def test_manifests_have_unique_identities_and_no_generated_objects(self):
        keys = set()
        for path in ROOT.glob("*/config/**/*.y*ml"):
            for doc in yaml.safe_load_all(path.read_bytes()):
                if not doc or "kind" not in doc:
                    continue
                for obj in doc["items"] if doc["kind"] == "List" else [doc]:
                    self.assertNotEqual(obj["kind"], "EndpointSlice", path)
                    if obj["kind"] in {"Deployment", "StatefulSet", "DaemonSet"}:
                        self.assertLessEqual(obj["spec"]["revisionHistoryLimit"], 2, path)
                    if obj["kind"] == "Secret":
                        for value in obj.get("data", {}).values():
                            self.assertRegex(value, r"^\${[A-Z][A-Z0-9_]*}$", path)
                        self.assertFalse(obj.get("stringData", {}).keys() - {"username", "uri", "port", "caSecretName"}, path)
                    if "metadata" not in obj:
                        continue
                    meta = obj["metadata"]
                    name = meta["name"]
                    if obj["kind"] == "Job" and meta.get("namespace") == "toolbox":
                        stage = path.stem.removeprefix("init-")
                        self.assertEqual(engine.JOBS[stage], str(path.relative_to(ROOT)))
                        name = name.replace("${STAGE}", stage)
                    key = obj["kind"], meta.get("namespace"), name
                    self.assertNotIn(key, keys, path)
                    keys.add(key)
        self.assertEqual(upstream.CRDS, ("gateway-api-crds", "envoy-gateway-crds", "cert-manager-crds", "external-secrets-crds"))
        self.assertNotIn(("Deployment", "poc-gateway", "envoy"), keys)
        self.assertNotIn(("Deployment", upstream.EG_NAMESPACE, "rls"), keys)
        self.assertIn(("APIService", None, "v1beta1.metrics.k8s.io"), keys)

    def test_service_namespaces_and_backend_grants(self):
        namespaces = {o["metadata"]["name"] for o in manifests.documents(*ROOT.glob("*/config/000-namespace.yaml"))}
        self.assertFalse(namespaces & {"poc", "scim", "scim-ui", "aspire", "mail"})
        for name in [*GROUPS["all"], "envoy"]:
            namespace = manifests.NAMESPACES[name]
            self.assertIn(namespace, namespaces)
            expected = {
                "envoy": "poc-gateway",
                "envoy-gateway": "envoygateway-system",
                "custom-extension": "envoygateway-system",
                "rls": "envoygateway-system",
                "valkey": "poc-gateway",
                "postgres": "poc-datastore",
                "backstage": "portal",
                "relay": "portal",
                "grouper-web": "grouper",
                "grouper-worker": "grouper",
                "scim-server-impl-go": "scimsandbox",
                "scim-server-ui-spring": "scimsandbox",
                "aspire-dashboard": "observability",
                "otel-collector": "observability",
            }.get(name, name)
            self.assertEqual(namespace, expected, name)

        ports = {
            (svc["metadata"]["namespace"], svc["metadata"]["name"]): {p["port"] for p in svc["spec"].get("ports", [])}
            for svc in services()
        }
        self.assertEqual(ports["observability", "aspire"], {80})
        self.assertEqual(ports["observability", "otel-collector"], {4317, 4318})
        self.assertEqual(ports["observability", "aspire-otlp"], {4317})
        self.assertEqual(ports["scimsandbox", "scim"], {80})
        self.assertEqual(ports["scimsandbox", "scim-ui"], {80})
        broker = yaml.safe_load((ROOT / "rabbitmq/config/cluster.yaml").read_bytes())
        ports["rabbitmq", "rabbitmq"] = {p["port"] for p in broker["spec"]["override"]["service"]["spec"]["ports"]}
        broker_pod = broker["spec"]["override"]["statefulSet"]["spec"]["template"]["spec"]
        (broker_container,) = broker_pod["containers"]
        management_port = broker_container["startupProbe"]["httpGet"]["port"]
        self.assertIn({"name": management_port, "containerPort": 80}, broker_container["ports"])
        self.assertEqual(broker_container["startupProbe"]["periodSeconds"], 1)
        for chart in ("headlamp", "vault"):
            for obj in helm_resources(chart, {"aliases": ALIASES}):
                if obj["kind"] == "Service":
                    ports[upstream.CHARTS[chart], obj["metadata"]["name"]] = {p["port"] for p in obj["spec"]["ports"]}
        grants = set()
        for path in ROOT.glob("*/config/reference-grant.yaml"):
            for grant in yaml.safe_load_all(path.read_bytes()):
                self.assertEqual(grant["kind"], "ReferenceGrant")
                for target in grant["spec"]["to"]:
                    target_id = (grant["metadata"]["namespace"], target["name"])
                    if target["kind"] == "Service":
                        self.assertEqual(target["group"], "")
                        self.assertIn(target_id, ports)
                    else:
                        self.assertEqual(target_id, ("observability", "otlp"))
                        self.assertEqual((target["group"], target["kind"]), ("gateway.envoyproxy.io", "Backend"))
                    for source in grant["spec"]["from"]:
                        grants.add((source["group"], source["kind"], source["namespace"], target_id))

        def backend_refs(item):
            if isinstance(item, list):
                for value in item:
                    yield from backend_refs(value)
            elif isinstance(item, dict):
                yield from item.get("backendRefs", [])
                for value in item.values():
                    yield from backend_refs(value)

        needed = set()
        documents = list(yaml.safe_load((ROOT / "portal/config/tool-routes.yaml").read_bytes()).values())
        for path in [*manifests.GATEWAY.glob("*/*.yml"), *ROOT.glob("*/config/route.yaml")]:
            documents.extend(yaml.safe_load_all(path.read_bytes()))
        for obj in documents:
            if not isinstance(obj, dict) or "kind" not in obj:
                continue
            kind = obj["kind"]
            ns = obj["metadata"].get("namespace")
            if kind in {"Gateway", "HTTPRoute", "BackendTrafficPolicy", "ClientTrafficPolicy", "SecurityPolicy"}:
                self.assertEqual(ns, "poc-gateway", obj["metadata"])
            for ref in backend_refs(obj):
                if ref["name"] == "local-idp":
                    self.assertEqual(ref["kind"], "Backend")
                    self.assertNotIn("namespace", ref)
                    continue
                target_id = (ref["namespace"], ref["name"])
                if ref.get("kind", "Service") == "Service":
                    self.assertIn(ref["port"], ports[target_id])
                else:
                    self.assertEqual((kind, ref["kind"], ref["port"]), ("EnvoyProxy", "Backend", 4317))
                needed.add((obj["apiVersion"].split("/")[0], kind, ns, target_id))
        self.assertEqual(grants, needed)

        policy = yaml.safe_load((ROOT / "httpbun/config/traffic-policy.yaml").read_bytes())
        self.assertEqual(policy["metadata"]["namespace"], manifests.NAMESPACES["httpbun"])
        self.assertEqual(policy["spec"]["targetRefs"], [{"group": "", "kind": "Service", "name": "httpbun"}])
        self.assertEqual(policy["spec"]["circuitBreaker"]["maxParallelRequests"], 64)

    def test_gateway_and_catalog_use_the_configured_issuer(self):
        issuer = "https://login.example.org/realms/test"
        lab = {"target": "core", "images": image_refs("core"), "aliases": ALIASES}
        with patch.dict(flux.ENDPOINTS, OIDC_ISSUER=issuer), tempfile.TemporaryDirectory() as tmp:
            routes = applied(plan.gateway(GROUPS["core"], snapshot(Path(tmp))))
            toolbox, = applied(plan.workload("toolbox", lab, {}))
        container, = toolbox["spec"]["template"]["spec"]["containers"]
        self.assertIn({"name": "OIDC_ISSUER", "value": issuer}, container["env"])
        policies = {o["metadata"]["name"]: o["spec"] for o in routes if o["kind"] == "SecurityPolicy"}
        self.assertEqual(policies["app-identity"]["oidc"]["provider"]["issuer"], issuer)
        for name in ("app-identity", "workload-api"):
            provider, = policies[name]["jwt"]["providers"]
            self.assertEqual(provider["issuer"], issuer)
            self.assertEqual(provider["remoteJWKS"]["uri"], issuer + "/protocol/openid-connect/certs")

    def test_api_authentication_uses_the_gateway_service_and_public_ca(self):
        ips = {"gateway": "192.0.2.1", "ad": "192.0.2.2", "toolbox": "192.0.2.3"}
        scoped = {(manifests.NAMESPACES[k] if k != "gateway" else "poc-gateway", k): v for k, v in ips.items()}
        scoped["unrelated", "gateway"] = "192.0.2.99"
        lab = {"images": {}, "aliases": manifests.host_aliases(scoped)}
        aliases = {a["ip"]: a["hostnames"] for a in lab["aliases"].values()}
        self.assertEqual(aliases[ips["ad"]], ["dc.directory.poc.test"])
        self.assertEqual(aliases[ips["toolbox"]], ["toolbox.directory.poc.test"])
        self.assertIn("sso.poc.localhost", aliases[ips["gateway"]])
        with patch.object(engine, "run") as run:
            engine.configure_api(lab["aliases"]["gateway"]["ip"], "public-ca\n")
        self.assertEqual(run.call_args.args[0][-2:], [ips["gateway"], "sso.poc.localhost"])
        (rule,) = json.loads(run.call_args.kwargs["input"])["jwt"]
        self.assertEqual(rule["issuer"]["certificateAuthority"], "public-ca\n")
        self.assertEqual(rule["issuer"]["url"], flux.ENDPOINTS["OIDC_ISSUER"])
        self.assertEqual(rule["issuer"]["audiences"], ["kubernetes"])
        self.assertEqual(rule["claimMappings"]["username"]["prefix"], "idp:")


class NodeRuntime(unittest.TestCase):
    def setUp(self):
        # A developer may already be running a lab in this checkout.
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(flux, "REPO", Path(tmp) / "infra.git"))
        self.enterContext(patch.object(flux, "STATE_DIR", Path(tmp)))
        self.enterContext(patch.object(engine, "STATE", Path(tmp) / "lab.json"))

    def test_flux_wait_respects_the_deployment_deadline(self):
        lab = {"target": "scim", "images": image_refs("scim"), "aliases": ALIASES, "run_id": "start1"}
        for name, minutes in [("grouper-web", 20), ("scim-server-ui-spring", 20), ("keycloak", 30), ("httpbun", 8)]:
            files = plan.workload(name, lab, {})
            spec = json.loads(files[f"sync/{name}.yaml"])["spec"]
            self.assertTrue(spec["wait"])
            self.assertEqual(spec["timeout"], f"{minutes}m")

    def test_local_git_updates_only_the_selected_groups(self):
        subprocess.run(["git", "init", "-q", "--bare", "--initial-branch=cluster", flux.REPO], check=True)
        (flux.STATE_DIR / "demo-accounts").write_text("private")
        core = flux.group("httpbun", [manifests.TEMPLATES["httpbun"]])
        sso = flux.group("keycloak", [manifests.TEMPLATES["keycloak"]])
        first, changed = flux.commit(core, reset=True)
        self.assertTrue(changed)
        self.assertEqual(flux.commit(core), (first, False))
        flux.commit(sso)
        tracked = set(flux.git("ls-tree", "-r", "--name-only", "HEAD").splitlines())
        self.assertEqual(tracked, set(core) | set(sso))
        flux.commit(flux.remove(["keycloak"]))
        self.assertEqual(flux.git("rev-parse", "HEAD^{tree}"), flux.git("rev-parse", first + "^{tree}"))

    def test_publish_refreshes_only_selected_unchanged_components(self):
        subprocess.run(["git", "init", "-q", "--bare", "--initial-branch=cluster", flux.REPO], check=True)

        def app(name, value="a", **opts):
            config = manifests.resource("ConfigMap", name, namespace="gitops", data={"key": value})
            return flux.group(name, [config], **opts)

        flux.commit({**app("same"), **app("content"), **app("policy"), **app("outside")}, reset=True)
        files = {**app("same"), **app("content", "b"), **app("policy", wait=True)}
        with patch.object(flux, "request_source") as source, patch.object(flux, "reconcile") as sync:
            flux.publish(files)
            self.assertEqual(sync.call_args.kwargs["refresh"], {"same"})
            flux.publish(files)
            self.assertEqual(sync.call_args.kwargs["refresh"], {"same", "content", "policy"})
            flux.publish(files, resync=())
            self.assertFalse(sync.call_args.kwargs["refresh"])
            source.assert_called_once()

    def test_stop_and_resume_leave_jobs_and_chart_values_untouched(self):
        subprocess.run(["git", "init", "-q", "--bare", "--initial-branch=cluster", flux.REPO], check=True)
        lab = {"target": "all", "run_id": "start1", "images": image_refs("all"), "aliases": ALIASES}
        files = plan.workload("keycloak", lab, {})
        files.update(flux.release("envoy-gateway", lab))
        first, _ = flux.commit(files, reset=True)
        names = ["keycloak", "envoy-gateway", "rls"]
        with patch.object(flux, "publish", side_effect=lambda files, **_: flux.commit(files)):
            self.assertEqual(flux.scale("stop", names), names[:2])
            stopped = flux.git("rev-parse", "HEAD")
            self.assertEqual(flux.git("rev-parse", "HEAD:resources"), flux.git("rev-parse", first + ":resources"))
            for name in names[:2]:
                patches = json.loads(flux.git("show", f"HEAD:sync/{name}.yaml"))["spec"]["patches"]
                self.assertEqual({yaml.safe_load(p["patch"])[0]["path"] for p in patches},
                                 {"/spec/replicas", "/spec/suspend"})
            flux.scale("stop", names)
            self.assertEqual(flux.git("rev-parse", "HEAD"), stopped)
            flux.scale("start", names)
            self.assertEqual(flux.git("rev-parse", "HEAD^{tree}"), flux.git("rev-parse", first + "^{tree}"))

    def test_runtime_refresh_only_repairs_newly_bound_workloads(self):
        subprocess.run(["git", "init", "-q", "--bare", "--initial-branch=cluster", flux.REPO], check=True)
        lab = {"target": "sso", "images": image_refs("sso"), "aliases": ALIASES, "run_id": "start1",
               "groups": ["toolbox", "httpbun"]}
        names = ["toolbox", "httpbun", "keycloak"]
        files = {}
        for name in names:
            files.update(plan.workload(name, lab, {}))
        flux.commit(files, reset=True)
        with (
            patch.object(engine, "runtime_versions", return_value={}) as versions,
            patch.object(flux, "request_source") as source,
            patch.object(flux, "reconcile") as sync,
        ):
            engine.refresh(lab, names)
            self.assertEqual(sync.call_args.kwargs["refresh"], {"keycloak"})
            source.assert_not_called()
            versions.return_value = {("keycloak", "Secret", "keycloak-keytab"): "2"}
            engine.refresh(lab, names)
            self.assertFalse(sync.call_args.kwargs["refresh"])
            source.assert_called_once()
            self.assertCountEqual(lab["groups"], names)

    def test_stack_pause_preserves_metrics_and_subscriptions(self):
        subprocess.run(["git", "init", "-q", "--bare", "--initial-branch=cluster", flux.REPO], check=True)
        lab = {"target": "all", "images": image_refs("all"), "aliases": ALIASES,
               "subscriptions": manifests.subscriptions("all"), "run_id": "first"}
        with tempfile.TemporaryDirectory() as tmp:
            files = plan.applications(lab, snapshot(Path(tmp) / "config"), {})
        files.update(plan.messaging(lab))
        first, _ = flux.commit(files, reset=True)
        names = sorted(engine.WORKLOADS)
        with patch.object(flux, "publish", side_effect=lambda files, **_: flux.commit(files)):
            flux.scale("pause", names)
            self.assertNotEqual(flux.git("rev-parse", "HEAD"), first)
            self.assertEqual(flux.git("rev-parse", "HEAD:resources"), flux.git("rev-parse", first + ":resources"))
            flux.scale("start", names)
            self.assertEqual(flux.git("rev-parse", "HEAD^{tree}"), flux.git("rev-parse", first + "^{tree}"))
            flux.scale("stop", names)
        tracked = flux.git("ls-tree", "--name-only", "HEAD:sync").splitlines()
        for name in (*flux.ORIGINS, "metrics-api", *flux.SUBSCRIPTIONS):
            self.assertIn(f"sync/{name}.yaml", files)
            self.assertNotIn(name + ".yaml", tracked)

    def test_smaller_start_preserves_publishers_until_their_subscriptions_stop(self):
        subprocess.run(["git", "init", "-q", "--bare", "--initial-branch=cluster", flux.REPO], check=True)
        flux.commit({}, reset=True)

        def start(target):
            images = image_refs(target)
            lab = {"target": target, "images": images, "aliases": ALIASES,
                   "subscriptions": engine.active_subscriptions(target)}
            files = plan.messaging(lab) if "relay" in images else {}
            for name in ("backstage", "relay", "grouper-worker"):
                if name in images:
                    files.update(plan.workload(name, lab, {}))
            flux.commit(files)
            return files

        def worker(files):
            obj, = applied(files, group="grouper-worker")
            return obj["spec"]["template"]["spec"]["containers"][0]

        slack = worker(start("rabbitmq"))
        self.assertIn("slack-loader.properties", json.dumps(slack))
        self.assertIn("notification-publisher", json.dumps(slack))
        self.assertEqual(worker(start("sso")), slack)
        start("backstage")
        relay = start("rabbitmq")[flux.directory("relay") + "/resources.yaml"]
        self.assertIn(b"--portal", relay)
        self.assertIn(b"serviceAccountToken", relay)
        self.assertIn(b"portal-notifications-user-credentials", relay)
        root = "HEAD:resources/portal/portal-notifications/"
        sources = yaml.safe_load(flux.git("show", root + "kustomization.yaml"))["resources"]
        self.assertCountEqual([yaml.safe_load(flux.git("show", root + p))["kind"] for p in sources],
                              ["RabbitmqSource", "PingSource"])
        self.assertTrue(json.loads(flux.git("show", "HEAD:sync/portal-notifications.yaml"))["spec"]["prune"])
        queue = json.loads(flux.git("show", "HEAD:sync/rabbitmq-portal.yaml"))["spec"]
        self.assertFalse(queue["prune"])
        self.assertEqual(queue["postBuild"]["substitute"]["QUEUE"], "grouper-portal")
        with patch.object(flux, "publish", side_effect=lambda files, **_: flux.commit(files)):
            flux.scale("stop", ["backstage"])
        tracked = flux.git("ls-tree", "-r", "--name-only", "HEAD")
        self.assertNotIn("portal-notifications", tracked)
        self.assertIn("sync/slack-notifications.yaml", tracked)
        self.assertIn("sync/rabbitmq-portal.yaml", tracked)
        relay = start("rabbitmq")[flux.directory("relay") + "/resources.yaml"]
        self.assertNotIn(b"--portal", relay)
        self.assertNotIn(b"serviceAccountToken", relay)

        both = worker(start("knative"))
        self.assertNotEqual(both["volumeMounts"], slack["volumeMounts"])
        self.assertEqual(worker(start("rabbitmq")), both)
        self.assertEqual(worker(start("sso")), both)
        with patch.object(flux, "publish", side_effect=lambda files, **_: flux.commit(files)):
            flux.scale("stop", ["relay", "grouper-worker"])
        self.assertEqual(engine.active_subscriptions("sso"), [])
        self.assertNotIn("notification-publisher", json.dumps(worker(start("sso"))))
        self.assertIn("rabbitmq-memberships.yaml", flux.git("ls-tree", "--name-only", "HEAD:sync"))

    def test_wait_rejects_previous_git_origins_and_stale_ready_conditions(self):
        origin = "cluster@sha1:abc"

        def state(source, applied, generation=1, handled="requested"):
            def group(name, revision):
                return {
                    "kind": "Kustomization", "metadata": {"name": name, "namespace": "gitops", "generation": 2},
                    "status": {"observedGeneration": 2 if name == "workspace" else generation,
                               "conditions": [{"type": "Ready", "status": "True"}],
                               "lastAppliedRevision": revision, "lastHandledReconcileAt": handled},
                }
            artifact = {"revision": "new", "metadata": {"org.opencontainers.image.revision": source}}
            return json.dumps({"items": [
                group("workspace", origin), group("app", applied),
                {"kind": "ExternalArtifact", "metadata": {"name": "app", "namespace": "gitops"},
                 "status": {"artifact": artifact}},
            ]})
        with (
            patch.object(flux.subprocess, "check_output", side_effect=[
                state("old", "new", 2), state(origin, "old", 2), state(origin, "new"),
                state(origin, "new", 2, "old"), state(origin, "new", 2),
            ]) as read,
            patch.object(flux, "reconcile_now", return_value="requested") as request,
            patch.object(flux.time, "sleep"),
        ):
            flux.reconcile(["app"], "abc", refresh={"app"})
            request.assert_called_once_with("Kustomization", ["app"])
            self.assertEqual(read.call_count, 5)

    def test_macos_and_linux_helm_binaries_do_not_share_a_cache_entry(self):
        engine.node_arch.cache_clear()
        self.addCleanup(engine.node_arch.cache_clear)
        with (
            patch.object(upstream.platform, "system", return_value="Darwin"),
            patch.object(upstream.platform, "machine", return_value="arm64"),
            patch.object(upstream, "matches", return_value=True),
            patch.object(subprocess, "check_output", return_value="aarch64\n") as probe,
            patch.object(engine, "run") as run,
        ):
            self.assertEqual(upstream.helm().name, "helm-darwin-arm64")
            engine.helm("template", "chart", "-f", "-")
            self.assertEqual(probe.call_args.kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(run.call_args.args[0][-5:], ["/opt/poc/helm-linux-arm64", "template", "chart", "-f", "-"])

    def test_failed_job_diagnostic_uses_the_attempted_artifact(self):
        name = "init-catalog"
        origin = "cluster@sha1:abc"
        failure = {"type": "Healthy", "reason": "HealthCheckFailed", "observedGeneration": 1}
        state = {"items": [
            {"kind": "Kustomization", "metadata": {"name": "workspace", "namespace": "gitops"},
             "status": {"conditions": [{"type": "Ready", "status": "True"}], "lastAppliedRevision": origin}},
            {"kind": "Kustomization", "metadata": {"name": name, "namespace": "toolbox", "generation": 1},
             "status": {"conditions": [failure], "lastAttemptedRevision": "old"}},
            {"kind": "ExternalArtifact", "metadata": {"name": name, "namespace": "toolbox"},
             "status": {"artifact": {"revision": "new", "metadata": {"org.opencontainers.image.revision": origin}}}},
        ]}
        stale = json.dumps(state)
        state["items"][1]["status"]["lastAttemptedRevision"] = "new"
        with (
            patch.object(subprocess, "check_output", side_effect=[stale, json.dumps(state)]) as read,
            patch.object(flux.time, "sleep"),
            patch.object(flux, "git", return_value="kind: Job\nmetadata: {name: init-catalog-new}"),
            self.assertRaisesRegex(SystemExit, "kubectl -n toolbox logs job/init-catalog-new"),
        ):
            flux.reconcile([name], "abc")
        self.assertEqual(read.call_count, 2)

    def test_prepare_blocks_a_second_writer_before_applying_manifests(self):
        with (
            patch.object(engine, "output", side_effect=["", "deployment.apps/postgres"]) as get,
            patch.object(flux, "publish") as apply,
            self.assertRaisesRegex(SystemExit, r"postgres.*\./stop\.sh"),
        ):
            engine.prepare("sso")
        self.assertIn("deployment/postgres", get.call_args.args[0])
        apply.assert_not_called()

    def test_runtime_secrets_cannot_be_published_even_inside_a_list(self):
        secret = manifests.resource("Secret", "private", namespace="tests", data={"key": "sensitive"})
        plaintext = manifests.resource("Secret", "private", namespace="tests", stringData={"password": "sensitive"})
        for obj in (secret, plaintext, {"kind": "List", "items": [secret]}):
            with self.assertRaisesRegex(ValueError, "Secrets"):
                flux.group("tests", [obj])
        with self.assertRaisesRegex(ValueError, "CRD"):
            flux.group("tests", json.dumps(plaintext).encode())

    def test_openbao_seal_is_generated_in_cluster_and_kept_out_of_git(self):
        generator, binding = manifests.documents("vault/config/external-secrets.yaml")
        self.assertEqual(generator["spec"]["length"], 32)
        self.assertEqual(generator["spec"]["encoding"], "base64")
        source = binding["spec"]
        self.assertEqual(source["refreshPolicy"], "CreatedOnce")
        self.assertEqual(source["target"]["creationPolicy"], "Orphan")
        self.assertTrue(source["target"]["immutable"])
        files = flux.application_secrets()
        policy = json.loads(files["sync/application-secrets.yaml"])["spec"]
        self.assertIn({"kind": "Secret", "name": "vault-seal"}, policy["postBuild"]["substituteFrom"])
        secrets = yaml.safe_load_all(files[flux.directory("application-secrets") + "/resources.yaml"])
        seal, = [obj for obj in secrets if obj["metadata"]["namespace"] == "vault"]
        self.assertEqual(seal["data"], {"key": "${VAULT_SEAL}"})
        self.assertEqual(seal["metadata"]["labels"]["kustomize.toolkit.fluxcd.io/ssa"], "IfNotPresent")
        self.assertTrue(seal["immutable"])

    def test_rabbitmq_gets_only_the_public_root_from_flux(self):
        cert = "-----BEGIN CERTIFICATE-----\nYWJj\n-----END CERTIFICATE-----\n"
        with patch.object(engine, "public_ca", return_value={
            "kind": "ClusterTrustBundle", "spec": {"trustBundle": cert},
        }):
            files, _ = engine.trust()
        folder = flux.directory("trust")
        self.assertEqual(files[f"{folder}/gateway.pem"], cert.encode())
        overlay = yaml.safe_load(files[f"{folder}/kustomization.yaml"])
        self.assertTrue(overlay["generatorOptions"]["disableNameSuffixHash"])
        self.assertEqual(overlay["secretGenerator"], [
            {"name": "rabbitmq-ca", "namespace": "rabbitmq", "files": ["ca.crt=gateway.pem"]},
        ])

    def test_removed_templates_disappear_from_the_next_artifact(self):
        files = flux.application_secrets()
        paths = [path for path in files if path.startswith("resources/")]
        path, = paths
        self.assertIn("ad-env", {obj["metadata"]["name"] for obj in yaml.safe_load_all(files[path])})
        with patch.object(flux, "tracked", return_value=[Path("postgres/config/credentials.yaml")]):
            updated = flux.application_secrets()
        self.assertEqual(updated.keys(), files.keys())
        self.assertEqual(list(yaml.safe_load_all(updated[path])), list(manifests.documents("postgres/config/credentials.yaml")))

    def test_initialization_jobs_wait_for_their_own_service(self):
        engine.save({"target": "all", "images": image_refs("all"), "aliases": ALIASES, "run_id": "first"})
        for stage in engine.JOBS:
            with (
                self.subTest(stage=stage),
                patch.dict(os.environ, {"RENEW_POC_KEYS": "0"}),
                patch.object(engine, "output", return_value='{"directories": {}, "requests": {}}'),
                patch.object(flux, "publish") as publish,
            ):
                engine.provision(stage)
                files, = publish.call_args.args
                spec = yaml.safe_load(files[f"sync/init-{stage}.yaml"])["spec"]
                self.assertNotIn("postBuild", spec)
                job, = applied(files, group="init-" + stage)
                self.assertEqual(job["metadata"]["name"], f"init-{stage}-first")
                self.assertNotIn("${", json.dumps(job))
                if stage in {"catalog", "promote"}:
                    self.assertEqual(spec["dependsOn"], [{"name": "catalog-secrets", "namespace": "external-secrets"}])
                else:
                    name = "ad" if stage == "directory" else "postgres"
                    self.assertEqual(spec["dependsOn"], [{"name": name, "namespace": manifests.NAMESPACES[name]}])

    def test_database_and_directory_jobs_share_one_revision(self):
        lab = {"target": "sso", "images": image_refs("sso"), "aliases": ALIASES, "run_id": "first"}
        engine.save(lab)
        with patch.object(flux, "publish") as publish:
            engine.provision("database", "directory")
        publish.assert_called_once()
        files, = publish.call_args.args
        for stage in ("database", "directory"):
            spec = yaml.safe_load(files[f"sync/init-{stage}.yaml"])["spec"]
            self.assertTrue(spec["wait"])
            job, = applied(files, group="init-" + stage)
            self.assertEqual(job["metadata"]["name"], f"init-{stage}-first")
            pod = job["spec"]["template"]["spec"]
            self.assertEqual(pod["containers"][0]["imagePullPolicy"], "Never")
            if stage == "directory":
                self.assertEqual(pod["hostAliases"][0]["ip"], ALIASES["ad"]["ip"])

        # The new command and name must arrive in one artifact even if the
        # child Kustomization and artifact are reconciled in opposite orders.
        template, = manifests.documents(engine.JOBS["database"])
        template["spec"]["template"]["spec"]["containers"][0]["args"] = ["echo second"]
        lab["images"]["toolbox"] = "example.org/toolbox:v2"
        engine.save(dict(lab, run_id="second"))
        with patch.object(manifests, "documents", return_value=[template]), patch.object(flux, "publish") as publish:
            engine.provision("database")
        second, = publish.call_args.args
        self.assertEqual(second["sync/init-database.yaml"], files["sync/init-database.yaml"])
        job, = applied(second)
        self.assertEqual(job["metadata"]["name"], "init-database-second")
        container, = job["spec"]["template"]["spec"]["containers"]
        self.assertEqual(container["args"], ["echo second"])
        self.assertEqual(container["image"], "example.org/toolbox:v2")
        self.assertEqual(container["imagePullPolicy"], "IfNotPresent")

    def test_database_job_selects_only_schemas_for_the_requested_apps(self):
        common = {"grouper/init.sql", "keycloak/init.sql"}
        portal = common | {"grouper/relay.sql", "scim/init.sql"}
        for target, expected in (
            ("sso", common), ("gateway-tests", common), ("scim", common | {"scim/init.sql"}), ("grouper", portal),
            ("backstage", portal | {"backstage/init.sql"}),
            ("vaultwarden", portal | {"vaultwarden/init.sql"}),
            ("all", portal | {"backstage/init.sql", "vaultwarden/init.sql"}),
        ):
            engine.save({"target": target, "images": image_refs(target), "aliases": ALIASES, "run_id": "start1"})
            with patch.object(flux, "publish") as publish:
                engine.provision("database")
            job, = applied(*publish.call_args.args)
            db, = job["spec"]["template"]["spec"]["containers"]
            env = {e["name"]: e["value"] for e in db["env"] if "value" in e}
            script, = db["args"]
            # Run the rendered selection logic without writing to a live database.
            script = 'psql() { echo "${!#}"; }\n' + script.replace("/run/scim-directories.json", "/dev/null")
            result = subprocess.check_output(["bash", "-euc", script], text=True,
                                             env={**os.environ, **env})
            self.assertCountEqual(result.splitlines(), expected, target)

    def test_initial_grouper_seed_runs_without_tomcat_or_a_competing_scheduler(self):
        lab = {"images": image_refs("grouper"), "aliases": ALIASES, "target": "grouper", "run_id": "start1",
               "directory": True, "groups": []}
        with patch.object(engine, "runtime_versions", return_value={}), patch.object(flux, "publish") as publish:
            engine.refresh(lab, ["grouper-worker", "grouper-web", "keycloak"], initialize_grouper=True)
        files, = publish.call_args.args
        self.assertEqual(publish.call_args.kwargs["wait_for"], ["init-grouper"])
        self.assertIn("sync/keycloak.yaml", files)
        self.assertNotIn("sync/grouper-worker.yaml", files)
        self.assertNotIn("sync/grouper-web.yaml", files)
        spec = yaml.safe_load(files["sync/init-grouper.yaml"])["spec"]
        self.assertTrue(spec["wait"])
        self.assertNotIn("postBuild", spec)
        self.assertCountEqual([dep["name"] for dep in spec["dependsOn"]], ["init-database", "init-directory", "runtime"])
        job = yaml.safe_load(files["resources/grouper/init-grouper/resources.yaml"])
        self.assertEqual(job["metadata"]["name"], "init-grouper-start1")
        self.assertNotIn("${", json.dumps(job))
        self.assertEqual(job["spec"]["backoffLimit"], 0)
        pod = job["spec"]["template"]["spec"]
        self.assertEqual(pod["restartPolicy"], "Never")
        container, = pod["containers"]
        self.assertEqual(container["args"], ["initialize"])
        self.assertFalse(any(k.endswith("Probe") for k in container))
        self.assertNotIn("grouper-events-user-credentials", json.dumps(pod))

    def test_profiles_publish_apps_with_their_startup_dependencies(self):
        # The dependency graph must be closed even on a fresh, small Cloud cluster.
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(subprocess.check_output(["python3", "scripts/export_config.py", tmp],
                                                  text=True, cwd=ROOT).strip())
            for target in ("toolbox", "core", "sso", "scim", "rabbitmq", "knative", "all"):
                lab = {"images": image_refs(target), "aliases": ALIASES, "target": target, "run_id": "start1",
                       "subscriptions": manifests.subscriptions(target)}
                files = plan.foundation(target)
                self.assertEqual("sync/application-secrets.yaml" in files, target != "toolbox")
                files.update(plan.applications(lab, config, {}))
                if "relay" in GROUPS[target]:
                    files.update(plan.messaging(lab))
                    components = applied(files, group="knative")
                    kinds = {o["kind"] for o in components}
                    self.assertIn("KnativeEventing", kinds)
                    self.assertEqual("KnativeServing" in kinds, target in {"knative", "all"})
                    for obj in components:
                        self.assertEqual("observability" in obj["spec"].get("config", {}),
                                         "otel-collector" in GROUPS[target])
                sync = {}
                for path, data in files.items():
                    if path.startswith("sync/"):
                        obj = yaml.safe_load(data)
                        name = Path(path).stem
                        self.assertEqual(obj["metadata"], {"name": name, "namespace": flux.namespace(name)})
                        self.assertNotEqual(obj["metadata"]["namespace"], "flux-system")
                        self.assertTrue(any(key.startswith(flux.directory(name) + "/") for key in files))
                        sync[name] = obj["spec"]
                for name in lab["images"].keys() & manifests.TEMPLATES.keys():
                    self.assertNotIn("suspend", sync[name])
                    if name == "grouper-worker":
                        self.assertEqual(sync[name]["dependsOn"], [{"name": "init-database", "namespace": "toolbox"}])
                        self.assertEqual(sync[name]["timeout"], "20m")
                    elif name not in flux.WORLD_CLIENTS:
                        self.assertNotIn("dependsOn", sync[name])
                    self.assertTrue(sync[name]["wait"], name)
                if "grouper-web" in sync:
                    self.assertCountEqual(sync["grouper-web"]["dependsOn"], [
                        {"name": "grouper-worker", "namespace": "grouper"},
                        {"name": "keycloak", "namespace": "keycloak"},
                    ])
                if "keycloak" in sync:
                    self.assertEqual(sync["keycloak"]["timeout"], "30m")
                    settings = sync["keycloak"]["postBuild"]["substitute"]
                    self.assertNotIn("RUN_ID", settings)
                    self.assertEqual(settings["KEYCLOAK_IMAGE"], lab["images"]["keycloak"])
                    job, server = yaml.safe_load_all(files[flux.directory("keycloak") + "/resources.yaml"])
                    self.assertEqual(job["metadata"]["name"], "init-keycloak-start1")
                    self.assertNotIn("${", json.dumps(job))
                    self.assertEqual(job["metadata"]["namespace"], "keycloak")
                    self.assertEqual(server["kind"], "Deployment")
                    realm, = job["spec"]["template"]["spec"]["containers"]
                    self.assertIn("--realm-only", realm["command"])
                    self.assertNotIn("envFrom", realm)
                    env = {item["name"]: item.get("value") for item in realm["env"]}
                    self.assertEqual(env["OIDC_ISSUER"], flux.ENDPOINTS["OIDC_ISSUER"])
                    self.assertEqual(env["KEYCLOAK_AVAILABILITYCHECK_ENABLED"], "true")
                if target == "all":
                    for app in ("scim-server-ui-spring", "grouper-web", "backstage", "vaultwarden",
                                "vault", "rabbitmq", "aspire-dashboard", "headlamp", "relay"):
                        self.assertIn({"name": "keycloak", "namespace": "keycloak"}, sync[app]["dependsOn"], app)
                    self.assertNotIn("dependsOn", sync["gateway"])
                shared = {"foundation", "configuration", "controllers", "crds"}
                if "postgres" in sync:
                    shared.add("init-database")
                for name, spec in sync.items():
                    self.assertEqual(spec["sourceRef"], {"name": name, "kind": "ExternalArtifact"})
                    for dep in spec.get("dependsOn", []):
                        self.assertIn(dep["name"], sync.keys() | shared)
                        self.assertEqual(dep.get("namespace", flux.namespace(name)), flux.namespace(dep["name"]))
                self.assertEqual("vault" in sync, target == "all")
                self.assertEqual("keycloak" in sync, "keycloak" in GROUPS[target])
                self.assertEqual("rabbitmq" in sync, "relay" in GROUPS[target])
                if "gateway" in sync:
                    self.assertEqual(sync["gateway"]["postBuild"]["substitute"]["OTEL_HOST"],
                                     "otel-collector.observability.svc.cluster.local")

    def test_flux_bootstrap_leaves_room_for_an_operator_rollout(self):
        def cpu(deployment):
            container, = deployment["spec"]["template"]["spec"]["containers"]
            return int(container["resources"]["requests"]["cpu"].removesuffix("m"))

        controllers = [obj for obj in flux.controllers() if obj["kind"] == "Deployment"]
        server, = [obj for obj in manifests.documents("flux/config/git.yaml") if obj["kind"] == "Deployment"]
        files = plan.messaging({"target": "all", "images": image_refs("all"), "aliases": ALIASES,
                                "subscriptions": manifests.subscriptions("all")})
        objects = list(yaml.safe_load_all(files[flux.directory("rabbitmq-operators") + "/resources.yaml"]))
        self.assertNotIn("Namespace", {obj["kind"] for obj in objects})
        operators = [obj for obj in objects if obj["kind"] == "Deployment"]
        self.assertCountEqual(list(map(cpu, operators)), [200, 300])
        spec = json.loads(files["sync/rabbitmq-operators.yaml"])["spec"]
        upstream_images = [o["spec"]["template"]["spec"]["containers"][0]["image"] for o in operators]
        self.assertCountEqual([f"{image['name']}:{image['newTag']}" for image in spec["images"]], upstream_images)
        for image in spec["images"]:
            self.assertRegex(image["digest"], r"^sha256:[0-9a-f]{64}$")
        patch, = spec["patches"]
        request, history = yaml.safe_load(patch["patch"])
        self.assertEqual(history, {"op": "add", "path": "/spec/revisionHistoryLimit", "value": 2})
        self.assertEqual(len(controllers), 4)
        self.assertTrue(all(controller["spec"]["revisionHistoryLimit"] == 2 for controller in controllers))
        # The existing 4-vCPU deployment can have just 100m left before Flux starts.
        self.assertLessEqual(cpu(server) + sum(map(cpu, controllers)) + int(request["value"].removesuffix("m")), 100)

    def test_flux_keeps_chart_bytes_and_helm_release_identity(self):
        files = flux.release("cert-manager")
        release = json.loads(files["resources/gitops/controllers/cert-manager.yaml"])
        spec = release["spec"]
        self.assertEqual(release["metadata"], {"name": "cert-manager", "namespace": "cert-manager"})
        self.assertFalse({"releaseName", "targetNamespace", "storageNamespace"} & spec.keys())
        chart = spec["chart"]["spec"]
        self.assertEqual(chart["sourceRef"], {"kind": "GitRepository", "name": "workspace", "namespace": "gitops"})
        self.assertEqual(files[chart["chart"].removeprefix("./")], upstream.fetch("cert-manager").read_bytes())
        self.assertEqual(spec["driftDetection"]["mode"], "enabled")
        self.assertIn("postRenderers", spec)
        collector = flux.release("otel-collector")
        spec = json.loads(collector[flux.directory("otel-collector") + "/otel-collector.yaml"])["spec"]
        for action in ("install", "upgrade"):
            self.assertTrue(spec[action]["disableTakeOwnership"])

    def test_valkey_reapply_requires_credentials_and_storage(self):
        secret = "secret/valkey-users"
        volume = "persistentvolumeclaim/valkey-data"
        with (
            patch.object(engine, "output") as get,
            patch.object(flux, "publish") as publish,
            patch.object(flux, "reconcile_now"),
        ):
            for found, missing in ((secret, volume), (volume, secret)):
                get.return_value = found
                with self.assertRaisesRegex(SystemExit, missing + r".*\./start.sh limits"):
                    engine.install("valkey")
            publish.assert_not_called()
            get.return_value = f"{secret}\n{volume}\n"
            engine.install("valkey")
            publish.assert_called_once()

    def test_standalone_headlamp_update_keeps_the_world_dependency(self):
        files = flux.release("headlamp", {"aliases": ALIASES})
        spec = yaml.safe_load(files["sync/headlamp.yaml"])["spec"]
        self.assertEqual(spec["dependsOn"], [{"name": "keycloak", "namespace": "keycloak"}])

    def test_shutdown_stops_gateway_controller_first_and_preserves_other_dependencies(self):
        obj = {"spec": {"selector": {"matchLabels": {"app.kubernetes.io/name": "example"}}}}
        with (
            patch.object(engine, "output", return_value=json.dumps(obj)),
            patch.object(engine, "run") as run,
        ):
            engine.scale("stop", ["envoy", "rls", "envoy-gateway", "valkey", "postgres", "ad"])
        commands = [call.args[0][len(engine.KUBECTL) + 2 :] for call in run.call_args_list]
        self.assertEqual([cmd[0] for cmd in commands], ["scale", "wait"] * 6)
        self.assertEqual(
            [cmd[1] for cmd in commands[::2]],
            [
                "deployment/envoy-gateway", "deployment/envoy", "deployment/rls", "deployment/valkey",
                "statefulset/postgres", "statefulset/ad",
            ],
        )

    def test_limits_resumes_the_stopped_controller_managed_deployment(self):
        for replicas in (0, 1):
            with (
                patch.object(engine, "output", return_value=json.dumps({"spec": {"replicas": replicas}})),
                patch.object(engine, "run") as run,
                patch.object(flux, "scale", return_value=[]),
            ):
                engine.scale("start", ["rls"])
            if replicas:
                run.assert_not_called()
            else:
                self.assertEqual(run.call_args.args[0][-5:], [
                    "-n", "envoygateway-system", "scale", "deployment/rls", "--replicas=1",
                ])

    def test_first_rollout_waits_for_the_real_keytab_version(self):
        lab = {"target": "sso", "images": image_refs("sso"), "aliases": ALIASES, "run_id": "first"}
        versions = {("keycloak", "ConfigMap", f"keycloak-{key}"): "1" for key in ("clients", "config", "catalog")}
        versions.update({("keycloak", "Secret", f"keycloak-{key}"): "2" for key in ("env", "vault")})
        self.assertEqual(plan.workload("keycloak", lab, versions, defer=True), {})

        versions["keycloak", "Secret", "keycloak-keytab"] = "42"
        # The keytab persists across a node stop. Only wire_runtime has the new directory inputs.
        self.assertEqual(plan.workload("keycloak", lab, versions, defer=True), {})
        files = plan.workload("keycloak", lab, versions)
        _, server = yaml.safe_load_all(files[flux.directory("keycloak") + "/resources.yaml"])
        stamps = server["spec"]["template"]["metadata"]["annotations"]["poc.localhost/runtime-versions"]
        self.assertIn("42", stamps.split(","))
        self.assertNotIn("-", stamps.split(","))

    def test_existing_secrets_do_not_start_scim_before_database_setup(self):
        lab = {"target": "scim", "images": image_refs("scim"), "aliases": ALIASES, "run_id": "second"}
        for name in ("scim-server-impl-go", "scim-server-ui-spring"):
            # A previous gateway-tests run already issued these Secrets and initialized world.
            versions = {("scimsandbox", "Secret", f"{name}-env"): "42"}
            self.assertEqual(plan.workload(name, lab, versions, defer=True), {}, name)
            self.assertIn(f"sync/{name}.yaml", plan.workload(name, lab, versions))

    def test_bootstrap_volume_changes_trigger_a_rollout_before_exec(self):
        deployment = deepcopy(manifests.TEMPLATES["grouper-web"])
        plan.bind_runtime_volumes(deployment, {
            ("grouper", "ConfigMap", "grouper-catalog"): "84",
            ("grouper", "ConfigMap", "grouper-connections"): "90",
            ("grouper", "ConfigMap", "grouper-settings"): "91",
            ("grouper", "Secret", "grouper-credentials"): "97",
            ("grouper", "Secret", "grouper-env"): "98",
            ("grouper", "Secret", "grouper-provisioning"): "99",
        })
        annotations = deployment["spec"]["template"]["metadata"]["annotations"]
        self.assertEqual(annotations["poc.localhost/runtime-versions"], "84,90,-,91,97,98,99")

    def test_foundation_uses_mirror_prune_to_keep_storage(self):
        files = plan.foundation("sso")
        sync = json.loads(files["sync/foundation.yaml"])["spec"]
        self.assertFalse(sync["prune"])
        self.assertNotIn("deletionPolicy", sync)
        self.assertIn("resources/gitops/foundation/postgres-data.yaml", files)
        self.assertNotIn("wait", sync)

    def test_small_profiles_share_access_and_certificates_without_allocating_app_storage(self):
        small, full = plan.foundation("core"), plan.foundation("all")
        resources = "resources/gitops/foundation/resources.yaml"
        self.assertEqual(small[resources], full[resources])
        self.assertNotIn("resources/gitops/foundation/postgres-data.yaml", small)
        objects = list(yaml.safe_load_all(small[resources]))
        self.assertFalse({"Deployment", "StatefulSet", "PersistentVolumeClaim"} & {o["kind"] for o in objects})
        self.assertIn(("ServiceAccount", "vault"), {(o["kind"], o["metadata"].get("namespace")) for o in objects})
        prefix = flux.directory("certificates") + "/"
        certificates = {p.removeprefix(prefix): data for p, data in small.items() if p.startswith(prefix)}
        self.assertFalse({str(p.relative_to(ROOT)) for p in ROOT.glob("*/config/certificate.yaml")} - certificates.keys())
        namespaces = {obj["metadata"]["namespace"] for data in certificates.values() for obj in yaml.safe_load_all(data)
                      if obj["kind"] == "Certificate"}
        self.assertTrue({"ad", "rabbitmq", "vault", "poc-gateway"} <= namespaces)

    def test_rebuilt_local_images_change_the_pod_template(self):
        ref = image_refs("toolbox")["toolbox"]
        cache = {"images": [{"repoTags": [ref, "localhost/unused:tag"], "id": "new-image"}]}
        with patch.dict(os.environ, {"POC_IMAGES": "local"}), patch.object(engine, "output", return_value=json.dumps(cache)):
            refs, revisions = engine.prepare_images("toolbox")
            self.assertEqual(revisions, {ref: "new-image"})
            lab = {"target": "toolbox", "images": refs, "aliases": ALIASES, "revisions": revisions}
            deployment, = applied(plan.workload("toolbox", lab, {}))
            tpl = deployment["spec"]["template"]
            self.assertEqual(tpl["metadata"]["annotations"]["poc.localhost/image-id"], "new-image")
            self.assertEqual(tpl["spec"]["containers"][0]["image"], ref)
            self.assertEqual(tpl["spec"]["containers"][0]["imagePullPolicy"], "Never")
            with self.assertRaisesRegex(SystemExit, "Missing local image"):
                engine.prepare_images("all")

    def builds(self, target, **env):
        with (
            patch.dict(os.environ, env, clear=True),
            patch("scripts.k3s.build.subprocess.run") as run,
            patch("builtins.print"),
        ):
            run.return_value.returncode = 0
            build("node", target)
        return [call.args[0] for call in run.call_args_list]

    def test_builds_in_the_runtime_store_and_preserves_cache_by_default(self):
        calls = self.builds("all")
        self.assertEqual(len(calls), 2 * len(images.BUILDS))
        for spec, compile_cmd, pin in zip(images.BUILDS.values(), calls[::2], calls[1::2], strict=True):
            self.assertIn("docker-container://node", compile_cmd)
            self.assertIn(f"type=image,name={spec['tag']},unpack=true", compile_cmd)
            self.assertIn(f"context={spec['context']}", compile_cmd)
            self.assertEqual(pin[-3:], ["label", spec["tag"], "io.cri-containerd.pinned=pinned"])
            if "dockerfile" in spec:
                self.assertIn("filename=" + spec["dockerfile"], compile_cmd)
        self.assertGreater(len(self.builds("backstage")), 2)

    def test_compact_build_prunes_only_after_pinning(self):
        compile_cmd, pin, prune = self.builds("eg-extension", POC_COMPACT_BUILD="1")
        self.assertIn("context=eg-extension/image", compile_cmd)
        self.assertIn("io.cri-containerd.pinned=pinned", pin)
        self.assertEqual(prune[-2:], ["prune", "--all"])
        with (
            patch("scripts.k3s.build.subprocess.run") as run,
            patch.dict(os.environ, {"POC_COMPACT_BUILD": "1"}, clear=True),
            patch("builtins.print"),
        ):
            run.return_value.returncode = 1
            with self.assertRaisesRegex(SystemExit, "Build failed"):
                build("node", "eg-extension")
            run.assert_called_once()

    def test_check_target_does_not_publish_an_image(self):
        (check,) = self.builds("backstage:config-check")
        self.assertIn("target=config-check", check)
        self.assertNotIn("--output", check)

    def test_exec_passes_credentials_and_multiline_values_separately_from_argv(self):
        body = b"body without newline"
        with (
            patch.object(engine, "run") as run,
            patch("sys.stdin", io.TextIOWrapper(io.BytesIO(body))),
            patch.dict(os.environ, {"GROUPER_WS_TOKEN": "test-sentinel"}),
        ):
            engine.execute(
                [
                    "-T",
                    "-e",
                    "GROUPER_WS_TOKEN",
                    "-e",
                    "STAFF=a\nb\n",
                    "toolbox",
                    "sh",
                    "-c",
                    'printf "%s\\n" "$GROUPER_WS_TOKEN" "$STAFF"; cat',
                ]
            )
        command = run.call_args.args[0]
        self.assertNotIn("test-sentinel", " ".join(command))
        self.assertNotIn("a\nb", " ".join(command))
        result = subprocess.check_output(command[command.index("--") + 1 :], input=run.call_args.kwargs["input"])
        self.assertEqual(result, b"test-sentinel\na\nb\n\n" + body)

    def test_exec_rejects_an_unknown_service(self):
        with self.assertRaisesRegex(SystemExit, "Usage"):
            engine.execute(["not-a-service", "true"])


class KubernetesLab(unittest.TestCase):
    def test_stateful_services_keep_a_single_writer_and_a_stable_identity(self):
        by_name = {s["metadata"]["name"]: s for s in services()}
        for name in ("ad", "postgres"):
            obj = manifests.TEMPLATES[name]
            self.assertEqual(obj["kind"], "StatefulSet")
            self.assertEqual(obj["spec"]["replicas"], 1)
            container, = obj["spec"]["template"]["spec"]["containers"]
            self.assertLessEqual({"cpu", "memory"}, container["resources"]["requests"].keys())
            headless = by_name[obj["spec"]["serviceName"]]
            self.assertEqual(headless["metadata"]["namespace"], obj["metadata"]["namespace"])
            self.assertEqual(headless["spec"]["clusterIP"], "None")
            self.assertEqual(headless["spec"]["selector"], by_name[name]["spec"]["selector"])
            self.assertNotEqual(by_name[name]["spec"].get("clusterIP"), "None")
        self.assertEqual(self.pod_spec("ad")["hostnameOverride"], "dc")

    def test_recreate_is_limited_to_deployments_that_cannot_overlap(self):
        exclusive = {"custom-extension", "keycloak", "grouper-worker", "vaultwarden"}
        specs = {name: manifests.TEMPLATES[name]["spec"] for name in manifests.TEMPLATES}
        self.assertEqual({name for name, spec in specs.items() if "strategy" in spec}, exclusive)
        for name in exclusive:
            self.assertEqual(specs[name]["strategy"], {"type": "Recreate"})
        eg = release_values("envoy-gateway", None)
        k8s = eg["config"]["envoyGateway"]["provider"]["kubernetes"]
        self.assertTrue(k8s["leaderElection"]["disable"])
        self.assertEqual(eg["deployment"]["envoyGateway"]["strategy"], {"type": "Recreate"})
        self.assertEqual(self.rate_limit["strategy"], {"type": "Recreate"})
        svc = {manifests.workload_name(s["metadata"]["name"]): s["spec"] for s in services()}
        for name in specs.keys() - exclusive - {"ad", "postgres"}:
            self.assertFalse(svc[name].get("publishNotReadyAddresses"), name)
        for name in ("backstage", "scim-server-ui-spring", "grouper-web", "scim-server-impl-go", "toolbox"):
            self.assertIn("readinessProbe", self.pod_spec(name)["containers"][0], name)

    def test_mounts_do_not_need_directories_inside_read_only_volumes(self):
        # On an empty volume crun cannot create a missing mount point after the parent is read-only.
        for name in GROUPS["all"]:
            pod = self.pod_spec(name)
            for container in pod.get("initContainers", []) + pod["containers"]:
                mounts = container.get("volumeMounts", [])
                readonly = {Path(m["mountPath"]) for m in mounts if m.get("readOnly")}
                for mount in mounts:
                    path = Path(mount["mountPath"])
                    self.assertFalse(readonly.intersection(path.parents), (name, path))

    @classmethod
    def setUpClass(cls):
        cls.lab = {"target": "all", "images": image_refs("all"), "aliases": ALIASES, "run_id": "first",
                   "subscriptions": manifests.subscriptions("all")}
        cls.charts = {}
        for name in upstream.CHARTS:
            rendered = helm_resources(name, cls.lab)
            cls.charts[name] = {(o["kind"], o["metadata"]["name"]): o for o in rendered}
        config = cls.charts["envoy-gateway"]["ConfigMap", "envoy-gateway-config"]
        cls.rate_limit = yaml.safe_load(config["data"]["envoy-gateway.yaml"])["provider"]["kubernetes"]["rateLimitDeployment"]

    def pod_spec(self, name):
        if name in upstream.CHARTS:
            return self.charts[name][manifests.workload_kind(name), name]["spec"]["template"]["spec"]
        if name == "rls":
            return self.rate_limit["patch"]["value"]["spec"]["template"]["spec"]
        return applied(plan.workload(name, self.lab, {}))[-1]["spec"]["template"]["spec"]

    def test_recovery_recognizes_chart_containers(self):
        import recovery

        items = []
        for name in ("vault", "otel-collector", "otel-target-allocator"):
            ref = manifests.workload_ref(name).split("/")[1]
            controller = self.charts[name][manifests.workload_kind(name), ref]
            pod = controller["spec"]["template"]["spec"]
            items.append({
                "metadata": {"namespace": manifests.NAMESPACES[name], "uid": name},
                "spec": pod,
                "status": {"phase": "Running", "containerStatuses": [{"ready": True, "restartCount": 0}]},
            })
        for extra in ({"namespace": "other"}, {"ownerReferences": [{"kind": "Job"}]}, {"deletionTimestamp": "now"}):
            items.append({**items[0], "metadata": {"namespace": "vault", "uid": "wrong", **extra}})
        with patch.object(recovery, "read", return_value=json.dumps({"items": items})):
            self.assertEqual(recovery.pods(), {n: (n, 0) for n in ("vault", "otel-collector", "otel-target-allocator")})

    def test_grouper_worker_loads_the_directory_only_during_initialization(self):
        name = "grouper-worker"
        loader = workload(name, self.lab, directory=True)
        def mounted_loader(pod):
            return next(m["subPath"] for m in pod["containers"][0]["volumeMounts"] if "subPath" in m)

        self.assertEqual(mounted_loader(loader["spec"]["template"]["spec"]), "directory-loader.properties")
        self.assertNotIn("notification-publisher", json.dumps(loader))
        self.assertNotIn("grouper-events", json.dumps(loader))
        self.assertEqual(mounted_loader(self.pod_spec(name)), "grouper-loader.properties")
        self.assertNotIn("serviceAccountToken", json.dumps(loader))
        self.assertNotIn("serviceAccountToken", json.dumps(self.pod_spec(name)))
        self.assertNotIn("serviceAccountToken", json.dumps(self.pod_spec("grouper-web")))
        lab = {"target": "grouper", "images": image_refs("grouper"), "aliases": ALIASES,
               "subscriptions": manifests.subscriptions("grouper")}
        self.assertIn("serviceAccountToken", json.dumps(self.pod_spec("relay")))
        self.assertNotIn("serviceAccountToken", json.dumps(workload("relay", lab)))

    def test_oidc_clients_use_the_gateway_service_only_for_the_issuer(self):
        cluster, = applied(plan.messaging(self.lab), group="rabbitmq")
        pod = cluster["spec"]["override"]["statefulSet"]["spec"]["template"]["spec"]
        expected = [{"ip": ALIASES["gateway"]["ip"], "hostnames": ["sso.poc.localhost"]}]
        self.assertEqual(pod["hostAliases"], expected)
        for chart in ("headlamp", "vault"):
            self.assertEqual(self.pod_spec(chart)["hostAliases"], expected, chart)

    def test_controller_uses_registry_image_for_rls(self):
        refs = images.resolve(manifests.image_refs("limits"))
        lab = {"images": refs, "target": "limits", "aliases": ALIASES}
        config = next(o for o in helm_resources("envoy-gateway", lab) if o["kind"] == "ConfigMap")
        provider = yaml.safe_load(config["data"]["envoy-gateway.yaml"])["provider"]["kubernetes"]
        rls = provider["rateLimitDeployment"]
        pod = rls["patch"]["value"]["spec"]["template"]["spec"]
        self.assertEqual(rls["container"]["image"], refs["rls"])
        self.assertEqual(pod["containers"][0]["image"], refs["rls"])
        self.assertEqual(pod["containers"][0]["imagePullPolicy"], "IfNotPresent")

    def test_controller_reloads_when_only_the_rls_image_registry_changes(self):
        def revision(registry):
            image = f"{registry}/rls@sha256:" + "a" * 64
            values = release_values("envoy-gateway", {"images": {"rls": image}})
            return values["deployment"]["pod"]["annotations"]["poc.localhost/controller-config"]

        self.assertNotEqual(revision("a.example.org"), revision("b.example.org"))

    def test_build_covers_every_local_image_once(self):
        self.assertSetEqual(set(GROUPS["all"]) - upstream.APP_CHARTS.keys() - {"rls"}, set(manifests.TEMPLATES))
        self.assertCountEqual(
            manifests.TEMPLATES,
            [yaml.safe_load(path.read_bytes())["metadata"]["name"]
             for pattern in ("deployment", "statefulset") for path in ROOT.glob(f"*/config/{pattern}*.yaml")],
        )
        for group in GROUPS:
            refs = image_refs(group)
            expected = set()
            for ref in refs.values():
                if ref.startswith("localhost/"):
                    expected.add(ref)
                else:
                    self.assertRegex(ref, r"@sha256:[0-9a-f]{64}$")
            self.assertCountEqual(expected, [build["tag"] for build in manifests.builds(group).values()])

    def test_workload_scopes(self):
        restricted = {"aspire-dashboard", "backstage", "grouper-web", "grouper-worker", "keycloak", "mailpit",
                      "mock-idp", "relay", "scim-server-impl-go", "scim-server-ui-spring", "vaultwarden"}
        for name in GROUPS["all"]:
            with self.subTest(name=name):
                pod = self.pod_spec(name)
                self.assertEqual(
                    pod.get("automountServiceAccountToken", name == "otel-collector"),
                    name in {"envoy-gateway", "custom-extension", "rls", "toolbox", "otel-collector", "mock-metrics"},
                )
                volumes = {v["name"]: v for v in pod["volumes"]}
                self.assertEqual(len(volumes), len(pod["volumes"]))
                if name == "vault":
                    claim, = self.charts[name]["StatefulSet", name]["spec"]["volumeClaimTemplates"]
                    self.assertEqual(claim["spec"]["accessModes"], ["ReadWriteOnce"])
                    volumes[claim["metadata"]["name"]] = {"persistentVolumeClaim": claim["spec"]}
                mounted = set()
                for c in pod.get("initContainers", []) + pod["containers"]:
                    self.assertTrue(c["securityContext"]["readOnlyRootFilesystem"])
                    if name in restricted:
                        security = {**pod.get("securityContext", {}), **c["securityContext"]}
                        self.assertTrue(security["runAsNonRoot"])
                        self.assertFalse(security["allowPrivilegeEscalation"])
                        self.assertIn("ALL", security["capabilities"]["drop"])
                        self.assertEqual(security["seccompProfile"]["type"], "RuntimeDefault")
                    expected = "IfNotPresent" if "@sha256:" in c["image"] else "Never"
                    self.assertEqual(c["imagePullPolicy"], expected)
                    for m in c["volumeMounts"]:
                        mounted.add(m["name"])
                        v = volumes[m["name"]]
                        if "emptyDir" in v and not (name == "vault" and v["name"] in {"home", "plugins"}):
                            self.assertEqual(v["emptyDir"]["medium"], "Memory")
                        if "hostPath" in v:
                            path = v["hostPath"]["path"]
                            self.assertTrue(path.startswith("/var/lib/poc/"))
                        if "configMap" in v and name in manifests.TEMPLATES:
                            self.assertTrue(m["readOnly"])
                self.assertEqual(mounted, set(volumes))

    def test_default_storage_class_serves_only_the_requested_claims(self):
        expected = {
            ("ad", "ad-config"), ("ad", "ad-data"), ("poc-datastore", "postgres-data"),
            ("toolbox", "toolbox-home"), ("toolbox", "toolbox-state"), ("poc-gateway", "valkey-data"),
            ("vaultwarden", "vaultwarden-data"),
        }
        for target, workloads in GROUPS.items():
            with self.subTest(target=target):
                claims = list(manifests.claims(target))
                actual = set()
                for obj in claims:
                    self.assertEqual(obj["kind"], "PersistentVolumeClaim")
                    spec = obj["spec"]
                    self.assertNotIn("storageClassName", spec)
                    self.assertNotIn("volumeName", spec)
                    self.assertEqual(spec["accessModes"], ["ReadWriteOnce"])
                    self.assertRegex(spec["resources"]["requests"]["storage"], r"^[1-9][0-9]*(Mi|Gi)$")
                    actual.add((obj["metadata"]["namespace"], obj["metadata"]["name"]))
                self.assertEqual(len(actual), len(claims))
                used = {
                    (manifests.NAMESPACES[name], volume["persistentVolumeClaim"]["claimName"])
                    for name in workloads
                    for volume in self.pod_spec(name)["volumes"]
                    if "persistentVolumeClaim" in volume
                }
                self.assertEqual(used, actual)
                if target == "all":
                    self.assertEqual(actual, expected)
                if target in {"toolbox", "core"}:
                    self.assertEqual(actual, {item for item in expected if item[0] == "toolbox"})
        # The Helm release is removed on shutdown. Its data must live outside that release.
        self.assertNotIn("PersistentVolumeClaim", {kind for kind, _ in self.charts["valkey"]})

    def test_node_paths_only_hold_live_shared_files(self):
        paths = {}
        for name in GROUPS["all"]:
            for volume in self.pod_spec(name)["volumes"]:
                if "hostPath" in volume:
                    key = volume["hostPath"]["path"].removeprefix("/var/lib/poc/")
                    paths.setdefault(key, set()).add(name)
        self.assertEqual(paths, {
            "eg-extension-socket": {"envoy-gateway", "custom-extension"},
            "metrics-data": {"rls", "tests", "mock-metrics"},
        })

    def test_socket_writers_prepare_their_own_directory(self):
        for name, path in (("custom-extension", "/eg-extension"), ("rls", "/metrics")):
            pod = self.pod_spec(name)
            setup, = pod["initContainers"]
            shared, = setup["volumeMounts"]
            self.assertEqual(shared["mountPath"], path)
            self.assertIn(shared, pod["containers"][0]["volumeMounts"])
            self.assertEqual(setup["command"], ["install", "-d", "-m", "0750", "-o", "10001", "-g", "10001", path])
            self.assertEqual(setup["securityContext"]["capabilities"], {"drop": ["ALL"], "add": ["CHOWN", "FOWNER"]})
            writer = pod["containers"][0]["securityContext"]
            self.assertTrue(writer["runAsNonRoot"])
            self.assertEqual((writer["runAsUser"], writer["runAsGroup"]), (10001, 10001))
            self.assertEqual(writer["capabilities"], {"drop": ["ALL"]})

    def test_toolbox_registers_the_same_fqdn_as_its_ssh_service(self):
        ips = {("toolbox", "toolbox"): "192.0.2.1", ("ad", "ad"): "192.0.2.2", ("poc-gateway", "gateway"): "192.0.2.3"}
        lab = {**self.lab, "aliases": manifests.host_aliases(ips)}
        toolbox = workload("toolbox", lab)["spec"]["template"]["spec"]
        self.assertEqual(toolbox["hostnameOverride"], "toolbox.directory.poc.test")
        self.assertNotIn("hostname", toolbox)
        self.assertNotIn(toolbox["hostnameOverride"], json.dumps(toolbox["hostAliases"]))
        self.assertIn("dc.directory.poc.test", json.dumps(toolbox["hostAliases"]))

    def test_gateway_token_and_test_credentials_are_separate(self):
        controller = self.pod_spec("envoy-gateway")
        tests = self.pod_spec("tests")
        self.assertEqual(controller["serviceAccountName"], "envoy-gateway")
        self.assertTrue(controller["automountServiceAccountToken"])
        self.assertFalse(tests["automountServiceAccountToken"])
        self.assertNotIn("client-keys", json.dumps(controller))
        volumes = {v["name"]: v for v in tests["volumes"]}
        credentials, ca = volumes["run-secrets"]["projected"]["sources"]
        self.assertEqual(credentials["secret"]["name"], "client-keys")
        self.assertEqual(ca["configMap"]["name"], "kube-root-ca.crt")
        self.assertNotIn("serviceAccountToken", json.dumps(volumes["run-secrets"]))
        self.assertCountEqual(
            [target for target in GROUPS if "tests" in GROUPS[target]], ["limits", "gateway-tests", "all"]
        )

    def test_secrets_are_required_and_trigger_container_replacement(self):
        name = "postgres"
        secret, = manifests.documents("postgres/config/credentials.yaml")
        dep = workload(name, self.lab)
        init, = yaml.safe_load((ROOT / "postgres/kustomization.yaml").read_bytes())["configMapGenerator"]
        self.assertEqual(init["files"], ["mounts/init-toolbox.sql"])
        self.assertEqual(set(secret["data"]), {"POSTGRES_PASSWORD", "TOOLBOX_DB_PASSWORD"})
        self.assertEqual(secret["data"]["POSTGRES_PASSWORD"], "${POSTGRES_PASSWORD}")
        self.assertNotIn("${POSTGRES_PASSWORD}", json.dumps(dep))
        ref = (secret["metadata"]["namespace"], "Secret", secret["metadata"]["name"])
        plan.bind_runtime_volumes(dep, {ref: "1"})
        updated = workload(name, self.lab)
        plan.bind_runtime_volumes(updated, {ref: "2"})
        self.assertNotEqual(dep["spec"]["template"]["metadata"], updated["spec"]["template"]["metadata"])

    def test_only_toolbox_mounts_the_per_service_database_scripts(self):
        expected = {f"{name}-sql": name for name in ("backstage", "grouper", "keycloak", "scim", "vaultwarden")}
        deployment = workload("toolbox", self.lab)
        maps = {m["name"]: m for path in ROOT.glob("*/kustomization.yaml")
                for m in yaml.safe_load(path.read_bytes())["configMapGenerator"] if m["name"].endswith("-sql")}
        self.assertEqual(maps.keys(), expected.keys())
        pod = deployment["spec"]["template"]["spec"]
        paths = {m["name"]: m["mountPath"] for m in pod["containers"][0]["volumeMounts"] if m.get("readOnly")}
        for volume in pod["volumes"]:
            name = volume.get("configMap", {}).get("name")
            if name in expected:
                self.assertEqual(paths[volume["name"]], "/run/configmaps/postgres/" + expected[name])
                self.assertEqual(maps[name]["namespace"], "toolbox")
                self.assertIn("mounts/postgres/init.sql", maps[name]["files"])
                source = ROOT / ("scimsandbox" if name == "scim-sql" else expected[name]) / "mounts/postgres"
                self.assertEqual(set(maps[name]["files"]),
                                 {str(path.relative_to(source.parents[1])) for path in source.rglob("*.sql")})
        for name in sorted(manifests.TEMPLATES.keys() - {"toolbox"}):
            for volume in manifests.TEMPLATES[name]["spec"]["template"]["spec"]["volumes"]:
                self.assertNotIn(volume.get("configMap", {}).get("name"), maps)

    def test_backstage_config_is_projected_and_rolled_out_without_host_mounts(self):
        name = "backstage"
        secret, _ = manifests.documents("backstage/config/credentials.yaml")
        config = next(m for m in yaml.safe_load((ROOT / "backstage/kustomization.yaml").read_bytes())["configMapGenerator"]
                      if m["name"] == "backstage-config")
        self.assertEqual(config["namespace"], "portal")
        self.assertEqual(set(config["files"]), {"mounts/app-config.backend.yaml", "mounts/app-config.integrations.yaml",
                                                 "mounts/examples/catalog.yaml"})
        self.assertIn("${BACKSTAGE_DB}", (ROOT / "backstage/mounts/app-config.backend.yaml").read_text())
        self.assertEqual(secret["metadata"]["namespace"], "portal")
        dep = workload(name, self.lab)
        template = dep["spec"]["template"]
        self.assertFalse(any("hostPath" in v for v in template["spec"]["volumes"]))
        template["metadata"]["annotations"] = {"example.org/team": "platform"}
        ref = ("portal", "ConfigMap", "backstage-config")
        plan.bind_runtime_volumes(dep, {ref: "1"})
        old = template["metadata"]["annotations"].copy()
        plan.bind_runtime_volumes(dep, {ref: "2"})
        self.assertNotEqual(template["metadata"]["annotations"], old)
        self.assertEqual(template["metadata"]["annotations"]["example.org/team"], "platform")

    def test_services_select_their_workload(self):
        pods = {}
        for name in manifests.TEMPLATES:
            obj = manifests.TEMPLATES[name]
            labels = obj["spec"]["template"]["metadata"]["labels"]
            self.assertEqual(labels["app.kubernetes.io/part-of"], "infra-poc")
            self.assertNotIn("app", labels)
            self.assertNotIn(manifests.MANAGED_BY, labels)
            self.assertEqual(obj["metadata"]["name"], name)
            self.assertTrue(obj["spec"]["selector"]["matchLabels"].items() <= labels.items())
            pods[name] = labels
        for name, role in (("grouper-web", "ws"), ("grouper-worker", "daemon")):
            self.assertEqual(pods[name]["app.kubernetes.io/name"], "grouper")
            self.assertEqual(pods[name]["app.kubernetes.io/component"], role)
        for svc in services():
            name, spec = svc["metadata"]["name"], svc["spec"]
            self.assertNotIn(manifests.MANAGED_BY, svc["metadata"]["labels"])
            if name == "rls":
                self.assertEqual(spec["selector"]["app.kubernetes.io/name"], "envoy-ratelimit")
            expected = "aspire-dashboard" if name == "aspire-otlp" else manifests.workload_name(name)
            if expected in pods:
                self.assertEqual(svc["metadata"]["namespace"], manifests.NAMESPACES[expected])
                targets = [key for key, labels in pods.items() if spec["selector"].items() <= labels.items()]
                self.assertEqual(targets, [expected], name)

    def test_service_port_names(self):
        ports = {}
        for svc in services():
            name = svc["metadata"]["name"]
            entries = svc["spec"].get("ports", [])
            self.assertEqual(len(entries), len({p["name"] for p in entries}), name)
            ports[name] = {(p["port"], p.get("protocol", "TCP")): p["name"] for p in entries}
            for number, protocol in ((80, "http"), (443, "https")):
                if (number, "TCP") in ports[name] or protocol in ports[name].values():
                    self.assertEqual(ports[name].get((number, "TCP")), protocol, name)
        self.assertEqual(ports["ad"][53, "UDP"], "dns")
        self.assertEqual(ports["ad"][53, "TCP"], "dns-tcp")
        for protocol in ("UDP", "TCP"):
            self.assertEqual(ports["ad"][88, protocol], "kerberos-" + protocol.lower())
        for name in ("gateway", "gateway-host"):
            self.assertEqual(ports[name][443, "TCP"], "https")
            self.assertEqual(ports[name][443, "UDP"], "quic")

    def test_api_and_network_boundaries(self):
        refs = {s["metadata"]["name"]: s["spec"] for s in services()}
        self.assertEqual(refs["gateway-pods"]["clusterIP"], "None")
        self.assertEqual(refs["gateway-pods"]["selector"], refs["gateway"]["selector"])
        env = self.pod_spec("keycloak")["containers"][0]["env"]
        self.assertIn({"name": "KC_PROXY_TRUSTED_ADDRESSES", "value": flux.ENDPOINTS["GATEWAY_PODS"]}, env)
        variables = {entry["name"]: entry.get("value") for entry in env}
        self.assertLess(list(variables).index("KC_HOSTNAME"), list(variables).index("KC_HOSTNAME_ADMIN"))
        self.assertEqual(variables["KC_HOSTNAME_ADMIN"], "$(KC_HOSTNAME)")
        self.assertFalse(refs["keycloak"].get("publishNotReadyAddresses"))
        probe = self.pod_spec("keycloak")["containers"][0]["readinessProbe"]
        self.assertEqual(probe["httpGet"], {
            "path": "/realms/master/.well-known/openid-configuration",
            "port": refs["keycloak"]["ports"][0]["port"],
        })
        self.assertEqual(
            [s for s in refs if refs[s].get("type") == "NodePort"], ["gateway-host", "envoy-gateway-admin"]
        )
        for service in ("gateway", "gateway-host", "gateway-pods"):
            self.assertEqual(refs[service]["selector"], {"gateway.networking.k8s.io/gateway-name": "example"})
        deployed = self.charts["envoy-gateway"]["Deployment", "envoy-gateway"]
        labels = deployed["spec"]["template"]["metadata"]["labels"]
        self.assertTrue(refs["envoy-gateway-admin"]["selector"].items() <= labels.items())
        self.assertEqual(upstream.APP_CHARTS.keys() & set(refs), {"otel-collector"})
        self.assertEqual(refs["httpbun"]["ports"][0]["name"], "http")
        self.assertEqual(refs["httpbun"]["selector"], {"app.kubernetes.io/name": "httpbun"})
        access = [obj for path in ROOT.glob("*/config/**/access.y*ml") for obj in yaml.safe_load_all(path.read_bytes())]
        self.assertCountEqual(
            [(obj["kind"], obj["subjects"]) for obj in access if obj.get("roleRef", {}).get("name") == "cluster-admin"],
            [
                ("ClusterRoleBinding", [{"kind": "ServiceAccount", "name": "toolbox", "namespace": "toolbox"}]),
                ("ClusterRoleBinding", [{"kind": "User", "name": "idp:admin", "apiGroup": "rbac.authorization.k8s.io"}]),
            ],
        )
        errors = {o["kind"]: o for o in access if o["metadata"]["name"] == "gateway-errors"}
        ns = manifests.NAMESPACES["custom-extension"]
        account = self.pod_spec("custom-extension")["serviceAccountName"]
        self.assertEqual(errors["ServiceAccount"]["metadata"]["namespace"], ns)
        self.assertEqual(errors["RoleBinding"]["metadata"]["namespace"], "poc-gateway")
        self.assertEqual(errors["RoleBinding"]["subjects"], [{"kind": "ServiceAccount", "name": account, "namespace": ns}])
        viewer = next(o for o in access if o["kind"] == "ClusterRole" and o["metadata"]["name"] == "poc-headlamp-view")
        for rule in viewer["rules"]:
            self.assertTrue(set(rule["verbs"]) <= {"get", "list", "watch"})
            self.assertNotIn("*", rule["apiGroups"])
            if "" in rule["apiGroups"]:
                self.assertNotIn("*", rule["resources"])
                self.assertNotIn("secrets", rule["resources"])
                self.assertFalse({r for r in rule["resources"] if "/" in r and r != "pods/log"})

    def test_real_endpoints_and_authenticated_metrics(self):
        service = next(s for s in services() if s["metadata"]["name"] == "shedding-origin")
        self.assertEqual(service["spec"]["ports"], [{"name": "http", "port": 80}])
        with tempfile.TemporaryDirectory() as tmp:
            files = plan.applications(dict(self.lab, target="limits", images=image_refs("limits")),
                                      snapshot(Path(tmp)), {})
        for name, budget in (("origin-a", "500m"), ("origin-b", "1000m")):
            sync = json.loads(files[f"sync/{name}.yaml"])["spec"]
            template = Template(files[flux.directory(name) + "/resources.yaml"].decode())
            deployment = json.loads(template.substitute(sync["postBuild"]["substitute"]))
            self.assertEqual((deployment["kind"], deployment["metadata"]["name"]), ("Deployment", name))
            self.assertEqual(deployment["spec"]["replicas"], 1)
            selector = deployment["spec"]["selector"]["matchLabels"]
            self.assertEqual(selector["app.kubernetes.io/instance"], name)
            pod = deployment["spec"]["template"]
            self.assertTrue(selector.items() <= pod["metadata"]["labels"].items())
            self.assertTrue(service["spec"]["selector"].items() <= pod["metadata"]["labels"].items())
            self.assertEqual(pod["metadata"]["annotations"]["poc.localhost/cpu-budget"], budget)
            self.assertEqual(pod["spec"]["containers"][0]["name"], "app")
            self.assertEqual(pod["spec"]["containers"][0]["image"], self.lab["images"]["httpbun"])
        api = yaml.safe_load((ROOT / "mock-metrics/config/api.yaml").read_bytes())
        self.assertEqual(api["metadata"]["annotations"]["cert-manager.io/inject-ca-from"], "mock-metrics/mock-metrics")
        self.assertNotIn("caBundle", api["spec"])
        self.assertNotIn("insecureSkipTLSVerify", api["spec"])

    def test_native_gateway_owns_proxy_and_optional_rate_limit_deployments(self):
        images = self.lab["images"]
        system = manifests.documents("gateway/config/infrastructure/system.yml")
        proxy = next(obj for obj in system if obj and obj["kind"] == "EnvoyProxy")
        envoy = proxy["spec"]["provider"]["kubernetes"]["envoyDeployment"]["container"]["image"]
        gateway = self.pod_spec("envoy-gateway")["containers"][0]["image"]
        self.assertRegex(envoy, r"^docker.io/envoyproxy/envoy:distroless-v.*@sha256:")
        self.assertRegex(gateway, r"^docker.io/envoyproxy/gateway:v.*@sha256:")
        for resource in [self.charts["envoy-gateway"]["Deployment", "envoy-gateway"], *services()]:
            self.assertNotIn("gateway.envoyproxy.io/owning-gateway-name", resource["metadata"]["labels"])
        for target in ("core", "limits", "all"):
            lab = dict(self.lab, target=target, images=image_refs(target))
            config = next(o for o in helm_resources("envoy-gateway", lab) if o["kind"] == "ConfigMap")
            settings = yaml.safe_load(config["data"]["envoy-gateway.yaml"])
            self.assertEqual(settings["provider"]["type"], "Kubernetes")
            provider = settings["provider"]["kubernetes"]
            self.assertEqual(provider["deploy"]["type"], "GatewayNamespace")
            watch = provider["watch"]
            self.assertEqual(watch["type"], "NamespaceSelector")
            self.assertNotIn("namespaces", watch)
            (rule,) = watch["namespaceSelector"]["matchExpressions"]
            self.assertEqual(rule["key"], "kubernetes.io/metadata.name")
            self.assertEqual(rule["operator"], "NotIn")
            self.assertTrue(
                {"cert-manager", "external-secrets", "kube-node-lease", "kube-public", "kube-system", "default"} <= set(rule["values"])
            )
            self.assertFalse(set(rule["values"]) & {"poc-gateway", "observability", "scimsandbox", "mailpit", "portal", upstream.EG_NAMESPACE})
            self.assertEqual(provider["shutdownManager"]["image"], gateway)
            if target == "core":
                self.assertNotIn("rateLimit", settings)
                self.assertNotIn("name", provider.get("rateLimitDeployment", {}))
            else:
                rls = provider["rateLimitDeployment"]
                self.assertEqual(rls["name"], "rls")
                pod = rls["patch"]["value"]["spec"]["template"]["spec"]
                self.assertEqual(pod["serviceAccountName"], "cpu-reader")
                self.assertEqual(pod["containers"][0]["image"], images["rls"])
                self.assertIn({"name": "certs", "secret": {"secretName": "envoy-rate-limit"}}, pod["volumes"])
        job = self.charts["envoy-gateway"]["Job", "envoy-gateway-certgen"]
        certgen = job["spec"]["template"]["spec"]["containers"][0]
        self.assertEqual(certgen["command"], ["envoy-gateway", "certgen"])
        self.assertIn("--disable-topology-injector", certgen["args"])
        self.assertEqual(certgen["image"], gateway)

    def test_controller_and_gateway_use_separate_namespaces(self):
        ns = "envoygateway-system"
        self.assertEqual(
            manifests.by_namespace(["envoy", "rls", "envoy-gateway", "valkey"]),
            {"poc-gateway": ["envoy", "valkey"], ns: ["rls", "envoy-gateway"]},
        )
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
            "hostname": "${OTEL_HOST}", "port": 4317,
        })
        for svc in services():
            if svc["metadata"]["name"] in {"rls", "envoy-gateway-admin"}:
                self.assertEqual(svc["metadata"]["namespace"], ns)

    def test_external_secrets_watches_all_namespaces_and_uses_separate_crds(self):
        files = engine.crds("external-secrets-crds")
        crds = list(yaml.safe_load_all(files[flux.directory("crds") + "/external-secrets-crds.yaml"]))
        self.assertCountEqual([o["metadata"]["name"] for o in crds], [
            "externalsecrets.external-secrets.io", "passwords.generators.external-secrets.io",
            "generatorstates.generators.external-secrets.io",
        ])
        name = "external-secrets"
        chart = self.charts[name]
        self.assertNotIn("CustomResourceDefinition", {kind for kind, _ in chart})
        pod = self.pod_spec(name)
        binding = chart["ClusterRoleBinding", "external-secrets-controller"]
        self.assertEqual(binding["subjects"], [
            {"kind": "ServiceAccount", "name": pod["serviceAccountName"], "namespace": name},
        ])
        rules = chart["ClusterRole", binding["roleRef"]["name"]]["rules"]
        self.assertFalse(any("serviceaccounts/token" in r["resources"] for r in rules))
        container, = pod["containers"]
        self.assertFalse(any(arg.startswith("--namespace") for arg in container["args"]))
        self.assertIn("--enable-secret-store-reconciler=false", container["args"])
        self.assertRegex(container["image"], r"@sha256:[a-f0-9]{64}$")
        resources = {
            (obj["kind"], obj["metadata"]["name"]): obj["spec"]
            for obj in yaml.safe_load_all((ROOT / name / "config/generators.yaml").read_bytes())
        }
        binding = resources["ExternalSecret", "runtime-keys"]
        self.assertEqual(binding["refreshPolicy"], "CreatedOnce")
        self.assertCountEqual([ref["sourceRef"]["generatorRef"]["name"] for ref in binding["dataFrom"]],
                              ["passwords", "runtime-keys"])
        self.assertEqual(resources["Password", "passwords"]["length"], 12)
        self.assertEqual(resources["Password", "runtime-keys"]["length"], 32)
        for name in ("passwords", "runtime-keys", "oidc-client"):
            self.assertEqual(resources["Password", name]["encoding"], "base64")
        self.assertEqual(resources["Password", "oidc-client"]["secretKeys"], ["client-secret"])
        self.assertEqual(resources["Password", "scim-token"]["secretKeys"], ["token"])
        template = binding["target"]["template"]
        self.assertEqual(template["mergePolicy"], "Merge")
        self.assertIn("htpasswd", template["data"]["MAILPIT_USERS"])

    def test_valkey_chart_prepares_its_acl_from_the_existing_secret(self):
        common = next(yaml.safe_load_all((ROOT / "external-secrets/config/generators.yaml").read_bytes()))
        auth = release_values("valkey", None)["auth"]
        self.assertTrue(auth["enabled"])
        self.assertEqual(auth["usersExistingSecret"], "valkey-users")
        self.assertEqual(
            {f"VALKEY_{name.upper()}" for name in auth["aclUsers"]},
            {key for key in common["spec"]["secretKeys"] if key.startswith("VALKEY_")},
        )
        for user in auth["aclUsers"].values():
            self.assertEqual(set(user), {"permissions"})
        self.assertFalse(any(kind == "Secret" for kind, _ in self.charts["valkey"]))
        pod = self.pod_spec("valkey")
        secret, = [v["name"] for v in pod["volumes"] if v.get("secret", {}).get("secretName") == "valkey-users"]
        self.assertIn(secret, {m["name"] for c in pod["initContainers"] for m in c["volumeMounts"] if m.get("readOnly")})
        server, = pod["containers"]
        self.assertNotIn(secret, {m["name"] for m in server["volumeMounts"]})
        self.assertEqual(
            [e["valueFrom"]["secretKeyRef"] for e in server["env"] if "secretKeyRef" in e.get("valueFrom", {})],
            [{"name": "valkey-users", "key": "default"}],
        )

    def test_cert_manager_chart_keeps_metrics_and_separate_crds(self):
        chart = self.charts["cert-manager"]
        self.assertNotIn("CustomResourceDefinition", {kind for kind, _ in chart})
        renderer, = yaml.safe_load((ROOT / "cert-manager/config/post-renderers.yaml").read_bytes())
        patch, = renderer["kustomize"]["patches"]
        self.assertEqual(patch["target"], {"group": "apps", "kind": "Deployment"})
        remove = yaml.safe_load(patch["patch"])["spec"]["template"]["metadata"]["annotations"]
        for name in ("cert-manager", "cert-manager-webhook", "cert-manager-cainjector"):
            pod = chart["Deployment", name]["spec"]["template"]
            scrape = {k for k in pod["metadata"]["annotations"] if k.startswith("prometheus.io/")}
            self.assertLessEqual(scrape, {k for k, v in remove.items() if v is None})
            container = pod["spec"]["containers"][0]
            self.assertIn(9402, [p["containerPort"] for p in container["ports"]])
            self.assertNotIn("--metrics-listen-address=0", container["args"])
            self.assertRegex(container["image"], r"@sha256:[a-f0-9]{64}$")
        hook = chart["Job", "cert-manager-startupapicheck"]
        self.assertEqual(hook["metadata"]["annotations"]["helm.sh/hook"], "post-install,post-upgrade")

    def test_headlamp_route_and_release_share_a_kustomization(self):
        chart = self.charts["headlamp"]
        self.assertFalse({"ClusterRoleBinding", "Secret", "HTTPRoute"} & {kind for kind, _ in chart})
        release = flux.release("headlamp", self.lab)
        route = yaml.safe_load(release[flux.directory("headlamp") + "/gateway/config/observability/headlamp.yml"])
        self.assertEqual(route["metadata"]["namespace"], "poc-gateway")
        (backend,) = route["spec"]["rules"][0]["backendRefs"]
        service = chart["Service", backend["name"]]
        self.assertEqual(service["metadata"]["namespace"], backend["namespace"])
        self.assertEqual(service["spec"]["ports"][0]["port"], backend["port"])
        pod = self.pod_spec("headlamp")
        container = pod["containers"][0]
        self.assertIn("-in-cluster-context-name=main", container["args"])
        self.assertIn("-oidc-ca-file=/run/configmaps/trust/gateway.pem", container["args"])
        for flag in ("-unsafe-use-service-account-token", "-proxy-auth", "-oidc-client-secret"):
            self.assertNotIn(flag, " ".join(container["args"]))
        projections = [s for v in pod["volumes"] for s in v.get("projected", {}).get("sources", [])]
        self.assertEqual([s["serviceAccountToken"]["audience"] for s in projections if "serviceAccountToken" in s], ["headlamp"])
        self.assertIn({"clusterTrustBundle": {"name": "gateway", "path": "gateway.pem"}}, projections)
        plugin, = [v["image"] for v in pod["volumes"] if v["name"] == "flux"]
        self.assertRegex(plugin["reference"], r"^ghcr.io/headlamp-k8s/headlamp-plugin-flux:v[0-9.]+@sha256:[a-f0-9]{64}$")
        self.assertIn({"name": "flux", "mountPath": "/headlamp/plugins", "subPath": "plugins", "readOnly": True},
                      container["volumeMounts"])

    def test_official_charts_use_native_selectors_and_manual_metrics(self):
        collector_service = next(s for s in services() if s["metadata"]["name"] == "otel-collector")
        for name in upstream.APP_CHARTS.keys() & set(GROUPS["all"]):
            docs = self.charts[name]
            dep = docs[manifests.workload_kind(name), name]
            self.assertEqual(dep["metadata"]["labels"][manifests.MANAGED_BY], "Helm")
            image = dep["spec"]["template"]["spec"]["containers"][0]["image"]
            self.assertRegex(image, r"@sha256:[0-9a-f]{64}$")
            if name in {"envoy-gateway", "valkey"}:
                self.assertEqual(dep["spec"]["strategy"]["type"], "Recreate")
            metadata = dep["spec"]["template"]["metadata"]
            self.assertFalse({"app", manifests.MANAGED_BY} & metadata["labels"].keys())
            self.assertFalse(any(k.startswith("prometheus.io/") for k in metadata.get("annotations", {})))
            svc = collector_service if name == "otel-collector" else docs["Service", name]
            self.assertTrue(svc["spec"]["selector"].items() <= metadata["labels"].items())
            self.assertFalse(any(kind == "CustomResourceDefinition" for kind, _ in docs))
        gateway = self.charts["envoy-gateway"]
        self.assertIn(19001, [p["port"] for p in gateway["Service", "envoy-gateway"]["spec"]["ports"]])
        settings = yaml.safe_load(gateway["ConfigMap", "envoy-gateway-config"]["data"]["envoy-gateway.yaml"])
        self.assertFalse(settings.get("telemetry", {}).get("metrics", {}).get("prometheus", {}).get("disable"))
        rls = settings["provider"]["kubernetes"]["rateLimitDeployment"]
        annotations = rls["patch"]["value"]["spec"]["template"]["metadata"]["annotations"]
        self.assertIsNone(annotations["prometheus.io/scrape"])
        self.assertFalse(release_values("envoy-gateway", None)["crds"]["enabled"])
        self.assertNotIn("deploymentStrategy", release_values("valkey", None))
        self.assertNotIn("extensionManager", release_values("envoy-gateway", None)["config"]["envoyGateway"])

    def test_target_allocator_assigns_declared_pod_monitors(self):
        allocator = self.charts["otel-target-allocator"]
        name = manifests.workload_ref("otel-target-allocator").split("/")[1]
        deployment = allocator["Deployment", name]
        release = flux.release("otel-target-allocator")
        spec = json.loads(release[flux.directory("otel-target-allocator") + "/otel-target-allocator.yaml"])["spec"]
        patch, = spec["postRenderers"][-1]["kustomize"]["patches"]
        self.assertEqual(patch["target"]["name"], name)
        container, = yaml.safe_load(patch["patch"])["spec"]["template"]["spec"]["containers"]
        self.assertEqual(container["name"], deployment["spec"]["template"]["spec"]["containers"][0]["name"])
        self.assertTrue(container["securityContext"]["readOnlyRootFilesystem"])
        service = allocator["Service", name]
        self.assertTrue(service["spec"]["selector"].items() <= deployment["spec"]["template"]["metadata"]["labels"].items())
        allocation = yaml.safe_load(allocator["ConfigMap", name + "-configmap"]["data"]["targetallocator.yaml"])
        collector = flux.release("otel-collector", self.lab)
        monitor = yaml.safe_load(collector[flux.directory("otel-collector") + "/rabbitmq/config/pod-monitor.yaml"])
        self.assertEqual(monitor["metadata"]["namespace"], "rabbitmq")
        self.assertEqual(allocation["prometheus_cr"]["pod_monitor_selector"], {})
        values = release_values("otel-collector", self.lab)
        receiver = values["alternateConfig"]["receivers"]["prometheus"]
        self.assertEqual(receiver["target_allocator"]["endpoint"], f"http://{name}.observability.svc.cluster.local")
        self.assertNotIn(("PodMonitor", "rabbitmq"), self.charts["otel-collector"])
        self.assertNotIn(("ClusterRole", "otel-target-allocator"), allocator)

    def test_helm_workload_startup_probes_run_every_second(self):
        for name, resources in self.charts.items():
            for (kind, workload), resource in resources.items():
                if kind not in {"Deployment", "StatefulSet", "DaemonSet"}:
                    continue
                pod = resource["spec"]["template"]["spec"]
                for container in pod["containers"] + pod.get("initContainers", []):
                    if probe := container.get("startupProbe"):
                        with self.subTest(chart=name, workload=workload, container=container["name"]):
                            self.assertEqual(probe.get("periodSeconds"), 1)

    def test_disallow_paths_outside_config_and_data(self):
        for path in (
            "/etc/passwd",
            "/var/lib/poc/../private",
            "/var/lib/poc/private",
            "/var/lib/poc/node/authentication.json",
            "/var/lib/poc/buildkit",
            "/var/lib/poc/storage",
            "/var/lib/poc/eg-extension-socket/other",
            "/var/lib/poc",
            "/poc-configs/missing",
        ):
            with self.assertRaises(ValueError):
                manifests.check_host_path(path)
