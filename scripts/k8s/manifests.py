"""Bind Kubernetes manifests and Helm values to the running node."""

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
}


def workload_name(service):
    return WORKLOAD_NAMES.get(service, service)


CORE = ["toolbox", "envoy-gateway", "eg-extension", "httpbun"]
SSO = ["ad", "postgres", "mailpit", "grouper-worker", "keycloak", "mock-idp"]
DASHBOARDS = ["headlamp", "aspire"]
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
    "all": CORE + SSO + DASHBOARDS + LIMITS + PORTAL + ["backstage", "tests"],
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
    }
)
VALUES = {
    "envoy-gateway": GATEWAY / "controller/values.yml",
    "rls": GATEWAY / "controller/values-limits.yml",
    "headlamp": ROOT / "headlamp/config/values.yaml",
    "valkey": ROOT / "valkey/config/values.yaml",
    "cert-manager": ROOT / "cert-manager/config/values.yaml",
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
    return template(name)["kind"] if name in WORKLOAD_FILES else "Deployment"


def workload_ref(name):
    return f"{workload_kind(name).lower()}/{name}"


def by_namespace(names):
    groups = {}
    for name in names:
        groups.setdefault(namespace_for(name), []).append(name)
    return groups


def namespaces():
    yield from yaml.safe_load_all((ROOT / "k8s/config/namespaces.yaml").read_bytes())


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
    return images


def build_refs(target):
    """Local builds only need project images, even if the target includes Helm releases."""
    return {
        image_key(name): ref
        for name, ref in workload_images(GROUPS[target]).items()
        if ref.startswith("localhost/")
    }


def chart_values(name, lab):
    """Helm receives public settings only, never the generated ACL or client passwords."""
    values = values_file(name)
    if name == "headlamp":
        values["hostAliases"] = lab["aliases"]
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


def services():
    # eg-extension uses a Unix socket, and the Grouper daemon does not serve requests.
    paths = {
        path.with_name("service.yaml")
        for name, path in WORKLOAD_FILES.items()
        if name not in {"custom-extension", "grouper-worker"}
    }
    paths.update({GATEWAY / "infrastructure/services.yml", ROOT / "loadshed/config/service.yaml"})
    for path in sorted(paths):
        yield from yaml.safe_load_all(path.read_bytes())


def check_host_path(path):
    path = Path(path)
    if ".." in path.parts or DATA not in path.parents:
        raise ValueError(f"Invalid node mount: {path}")
    if path.relative_to(DATA).parts[0] in {"k3s", "node", "buildkit", "private"}:
        raise ValueError(f"Reserved node mount: {path}")
