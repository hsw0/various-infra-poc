"""Bind Kubernetes manifests and Helm values to the running node."""

import os
from copy import deepcopy
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from . import upstream
from .images import BUILD_FOR, BUILDS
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


def documents(*paths):
    for path in paths:
        docs = yaml.load_all((ROOT / path).read_bytes(), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
        yield from (obj for obj in docs if obj is not None)


TEMPLATES = {
    obj["metadata"]["name"]: obj
    for obj in documents(*ROOT.glob("*/config/deployment*.yaml"), *ROOT.glob("*/config/statefulset*.yaml"))
}
NAMESPACES = {
    **upstream.CHARTS, "envoy": upstream.GATEWAY_NAMESPACE, "rls": upstream.EG_NAMESPACE,
    **{name: obj["metadata"]["namespace"] for name, obj in TEMPLATES.items()},
}


def workload_kind(name):
    if name in TEMPLATES:
        return TEMPLATES[name]["kind"]
    return "StatefulSet" if name == "vault" else "Deployment"


def workload_ref(name):
    if name == "otel-target-allocator":
        return "deployment/otel-ta"
    return f"{workload_kind(name).lower()}/{name}"


def by_namespace(names):
    groups = {}
    for name in names:
        groups.setdefault(NAMESPACES[name], []).append(name)
    return groups


def claims(target):
    paths = (ROOT / name / "config/storage.yaml" for name in GROUPS[target])
    return documents(*(p for p in paths if p.is_file()))


def builds(target):
    if target not in GROUPS:
        name = target.partition(":")[0]
        return {name: BUILDS[name]}
    selected = {BUILD_FOR.get(name) for name in GROUPS[target]}
    return {name: build for name, build in BUILDS.items() if name in selected}


def image_refs(target):
    """The chart owns its images, except the optional project-built RLS."""
    refs = {}
    for name in GROUPS[target]:
        if name in BUILD_FOR:
            refs[name] = BUILDS[BUILD_FOR[name]]["tag"]
        elif name in TEMPLATES:
            refs[name] = TEMPLATES[name]["spec"]["template"]["spec"]["containers"][0]["image"]
    return refs


def host_aliases(ips):
    aliases = {}
    for service in services():
        meta = service["metadata"]
        names = meta.get("annotations", {}).get("poc.localhost/host-aliases")
        if names:
            aliases[meta["name"]] = {"ip": ips[meta["namespace"], meta["name"]], "hostnames": names.split()}
    return aliases


def resource(kind, name, *, namespace, **fields):
    meta = {"name": name, "namespace": namespace}
    return dict(apiVersion="v1", kind=kind, metadata=meta, **fields)


@cache
def services():
    return tuple(documents(*sorted(ROOT.glob("*/config/service.yaml")), GATEWAY / "infrastructure/services.yml"))


def check_host_path(path):
    if Path(path) not in {DATA / "eg-extension-socket", DATA / "metrics-data"}:
        raise ValueError(f"Invalid shared node path: {path}")


def grouper_settings():
    settings, = documents("grouper/config/settings.yaml")
    for name in ("LDAP_URL", "LDAP_BIND_USER"):
        if value := os.getenv("POC_GROUPER_" + name):
            if name == "LDAP_URL" and urlsplit(value).username is not None:
                raise ValueError("Use the LDAP bind Secret for credentials")
            settings["data"][name] = value
    return settings


def subscriptions(target, existing=()):
    active = set(existing)
    if "relay" in GROUPS[target]:
        active.add("slack-notifications")
    if "backstage" in GROUPS[target]:
        active.add("portal-notifications")
    if target in {"knative", "all"}:
        active.add("event-display")
    return sorted(active)


def workload(name, lab, *, directory=False):
    """Set node-specific host aliases and keep only inputs used by the selected services."""
    obj = deepcopy(TEMPLATES[name])
    pod = obj["spec"]["template"]["spec"]
    # The kubelet already maps this Pod's own FQDN to its Pod IP.
    pod["hostAliases"] = [a for a in lab["aliases"].values() if pod.get("hostnameOverride") not in a["hostnames"]]
    workloads = GROUPS[lab["target"]]
    container = pod["containers"][0]
    omit = set()
    if name == "keycloak" and "otel-collector" not in workloads:
        container["env"].append({"name": "QUARKUS_OTEL_SDK_DISABLED", "value": "true"})
    if name == "grouper-worker":
        loader = next(m for m in container["volumeMounts"] if m.get("subPath") == "grouper-loader.properties")
        if directory or "slack-notifications" not in lab["subscriptions"]:
            omit = {"grouper-events"}
            credentials = "grouper-env"
            if directory:
                loader["subPath"] = "directory-loader.properties"
        elif "event-display" in lab["subscriptions"]:
            loader["name"] = "grouper-events"
        else:
            loader["subPath"] = "slack-loader.properties"
    if name == "relay" and "portal-notifications" not in lab["subscriptions"]:
        omit = {"keycloak-assertion", "ca-trust"}
        credentials = "notification-consumer"
        container.pop("args")
    if omit:
        # A directory-only worker and a Slack-only relay need no publisher credentials.
        pod["volumes"] = [v for v in pod["volumes"] if v["name"] not in omit]
        container["volumeMounts"] = [m for m in container["volumeMounts"] if m["name"] not in omit]
        container["envFrom"] = [s for s in container["envFrom"]
                                if "configMapRef" in s or s["secretRef"]["name"] == credentials]
    for volume in pod["volumes"]:
        if "hostPath" in volume:
            check_host_path(volume["hostPath"]["path"])
        if name == "toolbox" and volume["name"] == "ca-trust" and lab["target"] != "toolbox":
            # A standalone toolbox may already be running when the first CA is published.
            # Recreate it with required projections before running bootstrap.
            for source in volume["projected"]["sources"]:
                source["clusterTrustBundle"].pop("optional", None)
    return obj
