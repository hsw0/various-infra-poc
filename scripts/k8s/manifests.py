"""Bind Kubernetes manifests and Helm values to the running node."""

import base64
import hashlib
import json
from pathlib import Path

import yaml

from . import upstream
from .images import image_key

WORKLOAD_NAMES = {
    "aspire": "aspire-dashboard",
    "eg-extension": "custom-extension",
    "scim": "scim-server-impl-go",
    "scim-ui": "scim-server-ui-spring",
    "openbao": "vault",
    "opentelemetry-collector": "otel-collector",
    "targetallocator": "otel-target-allocator",
}


def workload_name(service):
    return WORKLOAD_NAMES.get(service, service)


CORE = ["toolbox", "envoy-gateway", "eg-extension", "httpbun"]
SSO = ["ad", "postgres", "mailpit", "grouper-worker", "keycloak", "mock-idp"]
OBSERVABILITY = ["aspire", "otel-collector"]
DASHBOARDS = ["headlamp"] + OBSERVABILITY
LIMITS = ["valkey", "rls", "mock-metrics"]
PORTAL = ["grouper-web", "scim", "scim-ui", "relay"]
SERVICE_GROUPS = {
    "toolbox": ["toolbox"],
    "core": CORE,
    "ad": CORE + ["ad"],
    "limits": CORE + LIMITS + ["tests"],  # The load routes need a backend EndpointSlice.
    "sso": CORE + SSO,
    "dashboards": CORE + SSO + DASHBOARDS,
    "gateway-tests": CORE + SSO + DASHBOARDS + LIMITS + ["tests"],
    "grouper": CORE + SSO + PORTAL,
    "backstage": CORE + SSO + PORTAL + ["backstage"],
    "vaultwarden": CORE + SSO + PORTAL + ["vaultwarden"],
    "openbao": CORE + SSO + PORTAL + ["vault"],
    "rabbitmq": CORE + SSO + PORTAL,
    "knative": CORE + SSO + PORTAL + OBSERVABILITY,
    "all": CORE + SSO + DASHBOARDS + LIMITS + PORTAL + ["backstage", "tests", "vaultwarden", "vault"],
}
GROUPS = {
    target: [workload_name(service) for service in services]
    for target, services in SERVICE_GROUPS.items()
}
HELM_WORKLOADS = {*upstream.APP_CHARTS, "rls"}
MANAGED_BY = "app.kubernetes.io/managed-by"
DATA = Path("/var/lib/poc")
ROOT = Path(__file__).resolve().parents[2]
GATEWAY = ROOT / "gateway/config"
WORKLOAD_FILES = {
    workload_name(service): ROOT / service / "config/deployment.yaml"
    for service in SERVICE_GROUPS["all"]
    if service not in HELM_WORKLOADS
}
WORKLOAD_FILES.update(
    {
        "ad": ROOT / "ad/config/statefulset.yaml",
        "postgres": ROOT / "postgres/config/statefulset.yaml",
        "grouper-web": ROOT / "grouper/config/deployment-web.yaml",
        "grouper-worker": ROOT / "grouper/config/deployment-worker.yaml",
        "scim-server-impl-go": ROOT / "scimsandbox/config/deployment-server.yaml",
        "scim-server-ui-spring": ROOT / "scimsandbox/config/deployment-ui.yaml",
        "relay": ROOT / "slack-relay/config/deployment.yaml",
    }
)
VALUES = {
    "envoy-gateway": GATEWAY / "controller/values.yml",
    "rls": GATEWAY / "controller/values-limits.yml",
    "headlamp": ROOT / "headlamp/config/values.yaml",
    "valkey": ROOT / "valkey/config/values.yaml",
    "cert-manager": ROOT / "cert-manager/config/values.yaml",
    "external-secrets": ROOT / "external-secrets/config/values.yaml",
    "knative-operator": ROOT / "knative/config/values.yaml",
    "otel-collector": ROOT / "otel-collector/config/values.yaml",
    "otel-target-allocator": ROOT / "otel-collector/config/target-allocator-values.yaml",
    "vault": ROOT / "vault/config/values.yaml",
}
# Publish exported files selected by the volume's items or a client directory below.
# A ConfigMap supplied independently (e.g. backstage-catalog) has no entry here.
CONFIG_SOURCES = {
    "ad-roster": "ad/mounts",
    "ad-domain": "ad/mounts",
    "backstage-config": "backstage/mounts",
    "backstage-sql": "backstage/mounts/postgres",
    "gateway-policies": "gateway/config",
    "gateway-lua": "gateway/mounts",
    "grouper-templates": "grouper/templates",
    "grouper-connections": "grouper/mounts/connections",
    "grouper-events": "grouper/mounts/events",
    "grouper-scripts": "grouper/mounts/scripts",
    "grouper-sql": "grouper/mounts/postgres",
    "keycloak-config": "keycloak/mounts",
    "keycloak-sql": "keycloak/mounts/postgres",
    "mock-idp-config": "mock-idp/mounts",
    "portal-config": "portal/config",
    "postgres-init": "postgres/mounts",
    "scim-sql": "scimsandbox/mounts/postgres",
    "tests-code": "tests",
    "toolbox-bootstrap": "bootstrap",
    "toolbox-kubeconfig": "toolbox/config",
    "vaultwarden-config": "vaultwarden/mounts",
    "vaultwarden-sql": "vaultwarden/mounts/postgres",
}


def namespace_for(name):
    if name == "envoy":
        return upstream.GATEWAY_NAMESPACE
    if name == "rls":
        return upstream.EG_NAMESPACE
    if name in upstream.CHARTS:
        return upstream.CHARTS[name]
    return template(name)["metadata"]["namespace"]


def workload_kind(name):
    if name == "vault":
        return "StatefulSet"
    return template(name)["kind"] if name in WORKLOAD_FILES else "Deployment"


def workload_ref(name):
    if name == "otel-target-allocator":
        return "deployment/otel-ta"
    return f"{workload_kind(name).lower()}/{name}"


def by_namespace(names):
    groups = {}
    for name in names:
        groups.setdefault(namespace_for(name), []).append(name)
    return groups


def namespaces():
    for path in sorted(ROOT.glob("*/config/000-namespace.yaml")):
        yield from yaml.safe_load_all(path.read_bytes())


def claims(target):
    for service in SERVICE_GROUPS[target]:
        path = ROOT / service / "config/storage.yaml"
        if path.is_file():
            yield from yaml.safe_load_all(path.read_bytes())


def rabbitmq_operators():
    for name in ("rabbitmq-cluster-operator", "rabbitmq-topology-operator"):
        source = upstream.fetch(name, upstream.ASSETS / (name + ".yaml"))
        for obj in yaml.load_all(source.read_bytes(), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
            # The component already owns the shared rabbitmq-system Namespace.
            if not obj or obj["kind"] == "Namespace":
                continue
            if obj["kind"] == "Deployment":
                # The two upstream controllers reserve 500m together for a single broker.
                controller, = obj["spec"]["template"]["spec"]["containers"]
                controller["resources"]["requests"]["cpu"] = "50m"
            yield obj


def template(name):
    if name not in WORKLOAD_FILES:
        raise ValueError(f"Unknown workload: {name}")
    return yaml.safe_load(WORKLOAD_FILES[name].read_bytes())


def values_file(name):
    return yaml.safe_load(VALUES[name].read_bytes())


def workload_images(names):
    images = {
        name: template(name)["spec"]["template"]["spec"]["containers"][0]["image"]
        for name in names
        if name not in HELM_WORKLOADS
    }
    if "rls" in names:
        images["rls"] = values_file("rls")["global"]["images"]["ratelimit"]["image"]
    return images


def image_refs(target):
    names = GROUPS[target]
    images = workload_images(names)
    if "envoy-gateway" in names:
        images["envoy-gateway"] = values_file("envoy-gateway")["global"]["images"]["envoyGateway"]["image"]
        system = yaml.safe_load_all((GATEWAY / "infrastructure/system.yml").read_bytes())
        proxy = next(obj for obj in system if obj and obj["kind"] == "EnvoyProxy")
        images["envoy"] = proxy["spec"]["provider"]["kubernetes"]["envoyDeployment"]["container"]["image"]
    for name in ("headlamp", "valkey"):
        if name in names:
            image = upstream.image_defaults(name) | values_file(name)["image"]
            images[name] = "{registry}/{repository}:{tag}".format(**image)
    if "otel-collector" in names:
        image = values_file("otel-collector")["image"]
        images["otel-collector"] = "{repository}@{digest}".format(**image)
    if "vault" in names:
        image = values_file("vault")["server"]["image"]
        images["vault"] = "{registry}/{repository}:{tag}".format(**image)
    return images


def build_refs(target):
    """Local builds only need project images, even if the target includes Helm releases."""
    return {
        image_key(name): ref
        for name, ref in workload_images(GROUPS[target]).items()
        if ref.startswith("localhost/")
    }


def chart_values(name, lab, *, config=ROOT):
    """Helm receives public settings only, never the generated ACL or client passwords."""
    values = values_file(name)
    if name == "otel-collector":
        values["alternateConfig"] = yaml.safe_load((config / "otel-collector/mounts/collector.yaml").read_bytes())
        if lab and "relay" in lab.get("images", {}):
            monitor = ROOT / "rabbitmq/config/pod-monitor.yaml"
            values["extraManifests"] = [yaml.safe_load(monitor.read_bytes())]
    if name == "otel-target-allocator":
        access = ROOT / "otel-collector/config/target-allocator-access.yaml"
        values["extraObjects"] = list(yaml.safe_load_all(access.read_bytes()))
    if name == "headlamp":
        values["hostAliases"] = lab["aliases"]
        # Keep the cross-namespace route and its optional Service in the same release.
        values["extraManifests"] = [(GATEWAY / "observability/headlamp.yml").read_text()]
    if name == "vault":
        server = values["server"]
        server["hostAliases"] = [alias for alias in lab["aliases"] if "sso.poc.localhost" in alias["hostnames"]]
        server["standalone"]["config"] = (ROOT / "vault/config/server.hcl").read_text()
    if name != "envoy-gateway":
        return values
    settings = values["config"]["envoyGateway"]
    if lab is None:
        # Install the controller on its own before eg-extension is deployed.
        settings.pop("extensionManager")
    elif "rls" in lab["images"]:
        overlay = values_file("rls")["config"]["envoyGateway"]
        settings["rateLimit"] = overlay["rateLimit"]
        rls = overlay["provider"]["kubernetes"]["rateLimitDeployment"]
        image = lab["images"]["rls"]
        values["global"]["images"]["ratelimit"]["image"] = image
        tpl = rls["patch"]["value"]["spec"]["template"]
        container = tpl["spec"]["containers"][0]
        container["image"] = image
        if "@sha256:" in image:
            container["imagePullPolicy"] = "IfNotPresent"
        if image in lab.get("revisions", {}):
            tpl["metadata"]["annotations"]["poc.localhost/rls-image"] = lab["revisions"][image]
        settings["provider"]["kubernetes"]["rateLimitDeployment"] = rls
    # The upstream chart mounts its ConfigMap but does not restart the controller on changes.
    checksum = hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
    values["deployment"]["pod"]["annotations"]["poc.localhost/controller-config"] = checksum
    return values


def host_aliases(ips):
    aliases = []
    for service in services():
        meta = service["metadata"]
        names = meta.get("annotations", {}).get("poc.localhost/host-aliases")
        if names:
            aliases.append({"ip": ips[meta["namespace"], meta["name"]], "hostnames": names.split()})
    return aliases


def resource(kind, name, *, namespace, **fields):
    meta = {"name": name, "namespace": namespace}
    return dict(apiVersion="v1", kind=kind, metadata=meta, **fields)


def services():
    # eg-extension uses a Unix socket, and the Grouper daemon does not serve requests.
    scim = {"scim-server-impl-go": "service-server.yaml", "scim-server-ui-spring": "service-ui.yaml"}
    paths = {
        path.with_name(scim.get(name, "service.yaml"))
        for name, path in WORKLOAD_FILES.items()
        if name not in {"custom-extension", "grouper-worker"}
    }
    paths.update({
        GATEWAY / "infrastructure/services.yml", ROOT / "loadshed/config/service.yaml", ROOT / "otel-collector/config/service.yaml",
    })
    for path in sorted(paths):
        yield from yaml.safe_load_all(path.read_bytes())


def check_host_path(path):
    if Path(path) not in {DATA / "eg-extension-socket", DATA / "metrics-data"}:
        raise ValueError(f"Invalid shared node path: {path}")


def public_configmaps(pod, namespace, config):
    for volume in pod["volumes"]:
        ref = volume.get("configMap", {})
        name = ref.get("name")
        if name not in CONFIG_SOURCES:
            continue
        directory = config / CONFIG_SOURCES[name]
        if name == "keycloak-config":
            clients = Path("realms/world/clients")
            # The deployment lists static files. Project client manifests into the
            # same directory that reconcile.sh already imports.
            static = [item for item in ref["items"] if Path(item["path"]).parent != clients]
            ref["items"] = static + [
                {"key": f"client.{path.name}", "path": path.relative_to(directory).as_posix()}
                for path in sorted((directory / clients).glob("*.yaml"))
            ]
        data = {}
        for item in ref["items"]:
            path = directory / item["path"]
            if not path.is_file() or path.resolve() != path or not path.is_relative_to(directory):
                raise ValueError(f"Invalid public config: {path}")
            if item["key"] in data:
                raise ValueError(f"Duplicate ConfigMap key in {name}: {item['key']}")
            data[item["key"]] = path.read_text(encoding="utf-8")
        yield resource("ConfigMap", name, namespace=namespace, data=data)


def workload(name, lab, config, *, credentials, directory=False):
    """Bind a workload to the node's immutable config and prepared image revisions."""
    obj = template(name)
    tpl = obj["spec"]["template"]
    pod = tpl["spec"]
    if name == "keycloak":
        env = pod["containers"][0]["env"]
        if "otel-collector" in lab["images"]:
            env.extend([
                {"name": "KC_TELEMETRY_ENDPOINT", "value": "http://otel-collector.observability.svc.cluster.local:4317"},
                {"name": "KC_TELEMETRY_LOGS_LEVEL", "value": "INFO"},
            ])
        else:
            env.append({"name": "QUARKUS_OTEL_SDK_DISABLED", "value": "true"})
    if name == "grouper-worker":
        worker = pod["containers"][0]
        if not directory and "relay" in lab["images"]:
            worker["envFrom"] = [
                {"prefix": "GROUPER_RABBITMQ_", "secretRef": {"name": "grouper-events-user-credentials"}},
                {"secretRef": {"name": "notification-publisher"}},
            ]
            if lab.get("target") in {"knative", "all"}:
                loader = next(m for m in worker["volumeMounts"] if m.get("subPath") == "grouper-loader.properties")
                loader["name"] = "grouper-events"
        else:
            pod["volumes"] = [v for v in pod["volumes"] if v["name"] != "grouper-events"]
            worker["volumeMounts"] = [m for m in worker["volumeMounts"] if m["name"] != "grouper-events"]
    # The kubelet already maps this Pod's own FQDN to its Pod IP.
    pod["hostAliases"] = [alias for alias in lab["aliases"] if pod.get("hostnameOverride") not in alias["hostnames"]]
    if name == "relay" and not lab["portal"]:
        portal_volumes = {"keycloak-assertion", "ca-trust"}
        pod["volumes"] = [volume for volume in pod["volumes"] if volume["name"] not in portal_volumes]
        container = pod["containers"][0]
        container["volumeMounts"] = [mount for mount in container["volumeMounts"] if mount["name"] not in portal_volumes]
        container.pop("args")
        container["envFrom"] = [ref for ref in container["envFrom"] if ref["secretRef"]["name"] == "notification-consumer"]
    for volume in pod["volumes"]:
        if "hostPath" in volume:
            check_host_path(volume["hostPath"]["path"])
        if name == "toolbox" and volume["name"] == "ca-trust":
            # A standalone toolbox may already be running when the first CA is published.
            # Recreate it with required projections before running bootstrap.
            providers = {"gateway": "envoy-gateway", "ad-dc": "ad"}
            for source in volume["projected"]["sources"]:
                anchor = source["clusterTrustBundle"]
                if providers[anchor["name"]] in lab["images"]:
                    anchor.pop("optional", None)
    annotations = {}
    namespace = obj["metadata"]["namespace"]
    result = list(public_configmaps(pod, namespace, config))
    if result:
        # Files mounted with subPath and applications that only read on startup need a rollout.
        annotations["poc.localhost/config"] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    for ct in pod["containers"]:
        if name == "grouper-worker" and directory:
            for mount in ct["volumeMounts"]:
                if mount.get("subPath") == "grouper-loader.properties":
                    mount["subPath"] = "directory-loader.properties"
        service = ct["name"]
        ref = lab["images"][service]
        ct["image"] = ref
        ct["imagePullPolicy"] = "IfNotPresent" if "@sha256:" in ref else "Never"
        if ref in lab.get("revisions", {}):
            annotations[f"poc.localhost/{service}-image"] = lab["revisions"][ref]
        data = {}
        for var in ct.get("env", []):
            if name in {"grouper-web", "grouper-worker"} and var["name"] in {"LDAP_URL", "LDAP_BIND_USER"}:
                var["value"] = credentials.get("POC_GROUPER_" + var["name"]) or var["value"]
            secret = var.get("valueFrom", {}).get("secretKeyRef")
            if not secret:
                continue
            key = secret["key"]
            if secret["name"] != f"{service}-env":
                raise ValueError(f"Unexpected Secret reference in {service}")
            value = credentials.get("POC_" + key)
            if not value:
                raise ValueError(f"Missing generated credential: {key}")
            data[key] = base64.b64encode(value.encode()).decode()
        if data:
            result.append(resource("Secret", f"{service}-env", namespace=namespace, data=data))
            annotations[f"poc.localhost/{service}-env"] = hashlib.sha256(
                json.dumps(data, sort_keys=True).encode()
            ).hexdigest()
    if annotations:
        tpl["metadata"].setdefault("annotations", {}).update(annotations)
    return [*result, obj]
