"""Render the desired Flux dependency graph before running any provisioning commands."""

from bootstrap.permissions import COMPONENT_NAME
from scripts.export_config import config_files
from . import flux, manifests, upstream
from .runtime import ROOT


def foundation(target):
    # Service identities, API access and isolation do not require a running workload.
    paths = ["gateway/config/infrastructure/access.yml", "toolbox/config/catalog-access.yaml"]
    for filename in ("access.yaml", "service-account.yaml", "network-policy.yaml"):
        paths.extend(sorted(ROOT.glob(f"*/config/{filename}")))
    files = flux.group("foundation", [*manifests.services(), *flux.read(*paths), manifests.grouper_settings()], prune=False)
    # WaitForFirstConsumer claims need a Pod. Keep earlier profiles' claims on disk.
    for claim in manifests.claims(target):
        files[f"{flux.directory('foundation')}/{claim['metadata']['name']}.yaml"] = flux.manifests([claim])
    if target != "toolbox":
        files.update(certificates())
        generators = flux.read("external-secrets/config/generators.yaml", *sorted(ROOT.glob("*/config/external-secrets.yaml")))
        files.update(flux.group("generators", generators, depends=("controllers",), wait=True, prune=False))
        files.update(flux.application_secrets())
    return files


def configuration(config):
    # The snapshot itself may be reached through /var -> /private/var on macOS.
    config = config.resolve()
    # Stable ConfigMap names also let the bootstrap Jobs mount the same public files.
    generators = sorted(p.relative_to(config) for p in config.glob("*/kustomization.yaml"))
    clients = sorted(p.relative_to(config) for p in config.glob("keycloak/mounts/realms/world/clients/*.yaml"))
    root = {
        "apiVersion": "kustomize.config.k8s.io/v1beta1", "kind": "Kustomization",
        "resources": [path.parent.name for path in generators],
        "generatorOptions": {"disableNameSuffixHash": True},
        "configMapGenerator": [{"name": "keycloak-clients", "namespace": "keycloak", "files": list(map(str, clients))}],
    }
    files = flux.group("configuration", [root], file="kustomization")
    for path in config_files(config, generators, clients):
        source = config / path
        if path.is_absolute() or ".." in path.parts or source.resolve() != source:
            raise ValueError(f"Invalid public config: {path}")
        files[f"{flux.directory('configuration')}/{path}"] = source.read_bytes()
    return files


def certificates():
    paths = ["cert-manager/config/ca.yaml", "ad/config/issuer.yaml",
             "gateway/config/infrastructure/certificate.yml", *sorted(ROOT.glob("*/config/certificate.yaml"))]
    return flux.group("certificates", flux.read(*paths), depends=("controllers",), wait=True)


def gateway(workloads, config):
    paths = sorted(ROOT.glob("*/config/reference-grant.yaml"))
    paths.extend(["aspire/config/otlp.yaml", "httpbun/config/traffic-policy.yaml",
                  "gateway/config/infrastructure/system.yml"])
    # Only the public files selected by export_config.py belong to the static route inventory.
    paths.extend(sorted((config / "gateway/config").glob("*/*.yml")))
    files = flux.group("gateway", flux.read(*paths))
    for name in ("vaultwarden", "vault"):
        if name in workloads:
            files[f"{flux.directory('gateway')}/{name}.yaml"] = flux.manifests(flux.read(f"{name}/config/route.yaml"))
    return files


def charts(lab, config):
    files = {}
    names = [name for name in manifests.GROUPS[lab["target"]] if name in upstream.APP_CHARTS]
    if "otel-collector" in names:
        names.append("otel-target-allocator")
    for name in names:
        files.update(flux.release(name, manifests.chart_values(name, lab, config=config)))
    return files


def grouper_init(lab):
    # Use exactly the same database, catalog and AD access as an interactive web GSH.
    pod = manifests.workload("grouper-web", lab)["spec"]["template"]["spec"]
    pod["restartPolicy"] = "Never"
    container, = pod["containers"]
    for probe in ("startupProbe", "readinessProbe", "livenessProbe"):
        del container[probe]
    container.update(name="initialize", args=["initialize"])
    job = {
        "apiVersion": "batch/v1", "kind": "Job",
        "metadata": {"name": "init-grouper-${RUN_ID}", "namespace": "grouper"},
        "spec": {"backoffLimit": 0, "activeDeadlineSeconds": 1200, "template": {"spec": pod}},
    }
    return flux.group("init-grouper", [job], wait=True, depends=("init-database", "init-directory", "runtime"),
                      postBuild={"substitute": {"RUN_ID": lab["run_id"]}})


def workload(name, lab, versions, *, unbound=None):
    obj = manifests.workload(name, lab, directory=lab.get("directory", False))
    configmaps = []
    if name == "toolbox":
        settings = {
            "TOOLBOX_IMAGE": lab["images"]["toolbox"],
            "WORKLOADS": " ".join(manifests.GROUPS[lab["target"]]),
        }
        for alias in lab["aliases"]:
            if "dc.directory.poc.test" in alias["hostnames"]:
                settings["AD_IP"] = alias["ip"]
        configmaps.append(manifests.resource("ConfigMap", "bootstrap-settings", namespace="toolbox", data=settings))
    # A retained keytab and catalog still describe the previous run. Starting Keycloak with
    # them can restart it during OpenBao's one-time discovery. Wait for wire_runtime.
    initializing = name == "keycloak" or (name in ("grouper-worker", "grouper-web") and lab.get("directory", False))
    bound = bind_runtime_volumes(obj, versions)
    if unbound is not None and (initializing or not bound):
        unbound.append(name)
        return {}
    if name == "keycloak":
        # One readiness boundary for the server and the public world issuer.
        job, = flux.read("keycloak/config/init-realm.yaml")
        return flux.group(name, [job, obj], wait=True, postBuild={"substitute": {
            "KEYCLOAK_IMAGE": lab["images"][name], "RUN_ID": lab["run_id"],
        }})
    # Let the worker initialize Grouper's schema once before the web JVM opens it.
    if name == "grouper-worker":
        return flux.group(name, [obj], depends=("init-database",), wait=True)
    depends = ("grouper-worker",) if name == "grouper-web" else ()
    return flux.group(name, [*configmaps, obj], depends=depends,
                      wait=name in {"toolbox", "postgres", "ad", "mock-metrics"})


def bind_runtime_volumes(workload, versions):
    """Roll out env and subPath consumers when a generated input changes. Never publish its value."""
    template = workload["spec"]["template"]
    refs = set()
    for container in template["spec"]["containers"]:
        for source in container.get("envFrom", []):
            for key, kind in (("secretRef", "Secret"), ("configMapRef", "ConfigMap")):
                if key in source:
                    refs.add((kind, source[key]["name"]))
    for volume in template["spec"].get("volumes", []):
        for source in volume.get("projected", {}).get("sources", [volume]):
            if "secret" in source:
                secret = source["secret"]
                refs.add(("Secret", secret.get("secretName") or secret["name"]))
            if "configMap" in source:
                name = source["configMap"]["name"]
                if name != "kube-root-ca.crt":
                    refs.add(("ConfigMap", name))
    namespace = workload["metadata"]["namespace"]
    current = [versions.get((namespace, kind, name), "-") for kind, name in sorted(refs)]
    if current:
        template["metadata"].setdefault("annotations", {})["poc.localhost/runtime-versions"] = ",".join(current)
    return "-" not in current


def applications(lab, config, versions, *, unbound=None):
    workloads = manifests.GROUPS[lab["target"]]
    files = {}
    for name in workloads:
        if name in manifests.WORKLOAD_FILES:
            files.update(workload(name, lab, versions, unbound=unbound))
    if lab["target"] == "toolbox":
        return files
    files.update(gateway(workloads, config))
    files.update(charts(lab, config))
    if "mock-metrics" in workloads:
        files.update(metrics())
    return files


def metrics():
    files = flux.group("metrics-api", flux.read("mock-metrics/config/api.yaml"),
                       depends=("mock-metrics", *flux.ORIGIN_BUDGETS))
    origin = manifests.read(ROOT / "mock-metrics/config/origins.yaml")
    for name, budget in flux.ORIGIN_BUDGETS.items():
        files.update(flux.group(name, [origin], wait=True, postBuild={"substitute": {
            "ORIGIN_NAME": name, "CPU_BUDGET": budget,
        }}))
    return files


def oidc_clients(catalog):
    clients = {"client"} | {app["client"] for app in catalog["requests"].values() if "client" in app}
    for client in sorted(clients - {"rabbitmq"}):  # The management UI uses a public client.
        if not COMPONENT_NAME.fullmatch(client):
            raise ValueError("Invalid catalog client")
        name = ("local" if client == "client" else client) + "-oidc-client"
        # OpenBao persists its client secret during one-time initialization.
        yield client, name, "CreatedOnce" if client == "openbao" else "OnChange"


def catalog_secrets(catalog):
    """Only approved clients and directories can acquire credentials."""
    generators = []
    vault, = flux.read("keycloak/config/vault.yaml")
    destinations = [vault]
    inputs = ["runtime-keys"]

    def issue(name, generator, policy="CreatedOnce"):
        spec = {"refreshPolicy": policy, "dataFrom": [{"sourceRef": {"generatorRef": {
            "apiVersion": "generators.external-secrets.io/v1alpha1", "kind": "Password", "name": generator,
        }}}]}
        generators.append({"apiVersion": "external-secrets.io/v1", "kind": "ExternalSecret",
                           "metadata": {"namespace": "external-secrets", "name": name}, "spec": spec})
        return spec

    tokens = set()
    for directory in catalog["directories"].values():
        if "secretRef" not in directory:
            token = f"scim-{directory['service']}-token"
            issue(token, "scim-token")
        else:
            token = directory["secretRef"]["name"]
        if not token.startswith("scim-"):
            raise ValueError("Only SCIM credentials can be read by catalog-init")
        tokens.add(token)

    for client, name, policy in oidc_clients(catalog):
        key = "OIDC_" + client.upper().replace("-", "_")
        spec = issue(name, "oidc-client", policy)
        spec["target"] = {"template": {
            "metadata": {"labels": {"reconcile.fluxcd.io/watch": "Enabled"}},
            "data": {key: '{{ index . "client-secret" }}'},
        }}
        inputs.append(name)
        reference = "${" + key + "}"
        vault["data"][f"world_{client}-oidc"] = reference
        if client in {"openbao", "vaultwarden"}:
            component = "vault" if client == "openbao" else client
            destinations.extend(flux.read(f"{component}/config/oidc-secret.yaml"))
        else:
            destinations.append(manifests.resource("Secret", name, namespace="poc-gateway",
                                                   data={"client-secret": reference}))

    # An empty resourceNames list would grant access to every Secret.
    access = {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role",
              "metadata": {"namespace": "external-secrets", "name": "catalog-init"},
              "rules": [{"apiGroups": [""], "resources": ["secrets"], "verbs": ["get"],
                         "resourceNames": sorted(tokens)}] if tokens else []}
    files = flux.group("catalog-generators", [access, *generators], depends=("generators",), wait=True, prune=False)
    files.update(flux.group("catalog-secrets", destinations, depends=("catalog-generators",),
                            postBuild={"substituteFrom": [{"kind": "Secret", "name": n} for n in inputs]}))
    return files


def notification_consumer(queue):
    name = queue + "-consumer"
    ref = {"name": "rabbitmq"}
    metadata = {"name": name, "namespace": "rabbitmq"}
    return [
        {"apiVersion": "rabbitmq.com/v1beta1", "kind": "User", "metadata": metadata, "spec": {
            "rabbitmqClusterReference": ref, "importCredentialsSecret": {"name": name},
        }},
        {"apiVersion": "rabbitmq.com/v1beta1", "kind": "Permission", "metadata": metadata, "spec": {
            "rabbitmqClusterReference": ref, "userReference": {"name": name}, "vhost": "world",
            "permissions": {"configure": "^$", "write": "^$", "read": f"^{queue}$"},
        }},
    ]


def messaging(lab):
    workloads = manifests.GROUPS[lab["target"]]
    checks = [{"apiVersion": "apps/v1", "kind": "Deployment", "namespace": "rabbitmq-system", "name": n}
              for n in ("rabbitmq-cluster-operator", "messaging-topology-operator")]
    checks.append({"apiVersion": "cert-manager.io/v1", "kind": "Certificate", "namespace": "rabbitmq-system",
                   "name": "messaging-topology-serving-cert"})
    files = flux.group("rabbitmq-operators", manifests.rabbitmq_operators(), depends=("controllers",),
                       prune=False, healthChecks=checks)
    cluster, = flux.read("rabbitmq/config/cluster.yaml")
    pod = cluster["spec"]["override"]["statefulSet"]["spec"]["template"]["spec"]
    pod["hostAliases"] = [alias for alias in lab["aliases"] if "sso.poc.localhost" in alias["hostnames"]]
    healthy = {
        "apiVersion": cluster["apiVersion"], "kind": "RabbitmqCluster",
        "current": "has(status.observedGeneration) && status.observedGeneration == metadata.generation && "
                   "status.conditions.exists(c, c.type == 'AllReplicasReady' && c.status == 'True')",
    }
    files.update(flux.group("rabbitmq", [cluster], depends=("rabbitmq-operators",), prune=False,
                            wait=True, healthCheckExprs=[healthy]))
    files.update(flux.group("rabbitmq-access", flux.read("rabbitmq/config/route.yaml", "rabbitmq/config/vhost.yaml"),
                            depends=("rabbitmq",), healthChecks=[{
                                "apiVersion": "rabbitmq.com/v1beta1", "kind": "Vhost",
                                "name": "world", "namespace": "rabbitmq",
                            }]))
    topology = list(flux.read("rabbitmq/config/failed-queues-policy.yaml", "knative/config/grouper-publisher.yaml"))
    serving = lab["target"] in {"knative", "all"}
    if serving:
        topology.extend(flux.read("rabbitmq/config/grouper-memberships.yaml"))
        topology.extend(notification_consumer("grouper-memberships"))
    streams = {"slack": ["knative/config/slack-source.yaml"]}
    if lab["portal"]:
        topology.extend(flux.read("rabbitmq/config/portal-publisher.yaml"))
        streams["portal"] = ["knative/config/portal-source.yaml", "knative/config/portal-ping.yaml"]
    for stream, paths in streams.items():
        queue = "grouper-" + stream
        topology.extend(flux.read(f"rabbitmq/config/{queue}.yaml"))
        topology.extend(notification_consumer(queue))
        files.update(flux.group(f"{stream}-notifications", flux.read(*paths),
                                depends=("knative", "rabbitmq-topology", "relay"), wait=True))
    files.update(flux.group("rabbitmq-topology", topology, depends=("rabbitmq-access", "application-secrets"),
                            prune=False, wait=True))
    files.update(flux.release("knative-operator", manifests.chart_values("knative-operator", lab)))
    components = [obj for obj in flux.read("knative/config/components.yaml")
                  if serving or obj["kind"] == "KnativeEventing"]
    if "otel-collector" not in workloads:
        components[0]["spec"].pop("config", None)
    files.update(flux.group("knative", components, depends=("knative-operator",), prune=False, wait=True))
    if serving:
        files.update(flux.group("event-display", flux.read("knative/config/grouper-events.yaml"),
                                depends=("knative", "rabbitmq-topology"), wait=True))
    return files
