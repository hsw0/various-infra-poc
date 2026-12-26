"""Bind Kubernetes manifests and Helm values to the running node."""

import hashlib
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from . import upstream
from .images import image_key
from .runtime import GROUPS, ROOT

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


MANAGED_BY = "app.kubernetes.io/managed-by"
DATA = Path("/var/lib/poc")
GATEWAY = ROOT / "gateway/config"


def read(path):
    return yaml.load(path.read_bytes(), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))


WORKLOAD_FILES = {
    read(path)["metadata"]["name"]: path
    for pattern in ("*/config/deployment*.yaml", "*/config/statefulset*.yaml")
    for path in ROOT.glob(pattern)
}
VALUES = {
    "envoy-gateway": GATEWAY / "controller/values.yml",
    "rls": GATEWAY / "controller/values-limits.yml",
    "knative-operator": ROOT / "knative/config/values.yaml",
    "otel-target-allocator": ROOT / "otel-collector/config/target-allocator-values.yaml",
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
    for service in GROUPS[target]:
        path = ROOT / service / "config/storage.yaml"
        if path.is_file():
            yield from yaml.safe_load_all(path.read_bytes())


def template(name):
    if name not in WORKLOAD_FILES:
        raise ValueError(f"Unknown workload: {name}")
    return read(WORKLOAD_FILES[name])


def values_file(name):
    return read(VALUES.get(name, ROOT / name / "config/values.yaml"))


def image_refs(target):
    """Resolve our own Pod templates. Helm owns its chart images."""
    names = GROUPS[target]
    refs = {name: template(name)["spec"]["template"]["spec"]["containers"][0]["image"]
            for name in names if name in WORKLOAD_FILES}
    if "rls" in names:
        refs["rls"] = values_file("rls")["global"]["images"]["ratelimit"]["image"]
    return refs


def build_refs(target):
    """Local builds only need project images, even if the target includes Helm releases."""
    return {
        image_key(name): ref
        for name, ref in image_refs(target).items()
        if ref.startswith("localhost/")
    }


def bind_images(template, lab):
    for container in template["spec"]["containers"]:
        name = container["name"]
        image = lab["images"][name]
        container["image"] = image
        container["imagePullPolicy"] = "IfNotPresent" if "@sha256:" in image else "Never"
        if revision := lab.get("revisions", {}).get(image):
            template["metadata"].setdefault("annotations", {})[f"poc.localhost/{name}-image"] = revision


def gateway_values(lab):
    values = values_file("envoy-gateway")
    settings = values["config"]["envoyGateway"]
    if lab is None:
        # Install the controller on its own before eg-extension is deployed.
        settings.pop("extensionManager")
    elif "rls" in lab["images"]:
        overlay = values_file("rls")["config"]["envoyGateway"]
        rls = overlay["provider"]["kubernetes"]["rateLimitDeployment"]
        bind_images(rls["patch"]["value"]["spec"]["template"], lab)
        values["global"]["images"]["ratelimit"]["image"] = lab["images"]["rls"]
        settings["rateLimit"] = overlay["rateLimit"]
        settings["provider"]["kubernetes"]["rateLimitDeployment"] = rls
    # The chart mounts its ConfigMap but does not restart the controller on changes.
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
    for path in sorted(ROOT.glob("*/config/service*.yaml")) + [GATEWAY / "infrastructure/services.yml"]:
        if path.name != "service-account.yaml":
            yield from yaml.safe_load_all(path.read_bytes())


def check_host_path(path):
    if Path(path) not in {DATA / "eg-extension-socket", DATA / "metrics-data"}:
        raise ValueError(f"Invalid shared node path: {path}")


def grouper_settings():
    settings = yaml.safe_load((ROOT / "grouper/config/settings.yaml").read_bytes())
    for name in ("LDAP_URL", "LDAP_BIND_USER"):
        if value := os.getenv("POC_GROUPER_" + name):
            if name == "LDAP_URL" and urlsplit(value).username is not None:
                raise ValueError("Use the LDAP bind Secret for credentials")
            settings["data"][name] = value
    return settings


def workload(name, lab, *, directory=False):
    """Bind a workload to the node's immutable config and prepared image revisions."""
    obj = template(name)
    tpl = obj["spec"]["template"]
    pod = tpl["spec"]
    workloads = GROUPS[lab["target"]]
    if name == "keycloak" and "otel-collector" not in workloads:
        pod["containers"][0]["env"].append({"name": "QUARKUS_OTEL_SDK_DISABLED", "value": "true"})
    if name == "grouper-worker":
        worker = pod["containers"][0]
        loader = next(m for m in worker["volumeMounts"] if m.get("subPath") == "grouper-loader.properties")
        if not directory and "relay" in workloads:
            worker["envFrom"].extend([
                {"prefix": "GROUPER_RABBITMQ_", "secretRef": {"name": "grouper-events-user-credentials"}},
                {"secretRef": {"name": "notification-publisher"}},
            ])
            if lab["target"] in {"knative", "all"}:
                loader["name"] = "grouper-events"
            else:
                loader["subPath"] = "slack-loader.properties"
        else:
            if directory:
                loader["subPath"] = "directory-loader.properties"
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
        if name == "toolbox" and volume["name"] == "ca-trust" and lab["target"] != "toolbox":
            # A standalone toolbox may already be running when the first CA is published.
            # Recreate it with required projections before running bootstrap.
            for source in volume["projected"]["sources"]:
                source["clusterTrustBundle"].pop("optional", None)
    bind_images(tpl, lab)
    return obj
