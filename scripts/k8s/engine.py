#!/usr/bin/env python3
"""Manage only this checkout's Kubernetes node, without using a host kubeconfig."""

import argparse
import base64
import json
import os
import re
import secrets
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path.insert(0, str(ROOT))

from scripts.k8s import images, manifests, upstream
from scripts.k8s.runtime import EXEC, KUBECONFIG, NAME, NODE, STATE, node_arch

KUBECTL = [*NODE, "kubectl", f"--kubeconfig={KUBECONFIG}"]
GATEWAY = [*KUBECTL, "-n", upstream.GATEWAY_NAMESPACE]
TOOLBOX = [*KUBECTL, "-n", "toolbox", "exec", "deployment/toolbox", "--"]
WORKLOADS = {*manifests.GROUPS["all"], "envoy", "otel-target-allocator"}


def workload_kube(name):
    return [*KUBECTL, "-n", manifests.namespace_for(name)]


def wait_for_workloads(names, timeout):
    for namespace, group in manifests.by_namespace(names).items():
        run(
            [
                *KUBECTL,
                "-n",
                namespace,
                "rollout",
                "status",
                *(manifests.workload_ref(name) for name in group),
                f"--timeout={timeout}s",
            ]
        )


def run(command, **kwargs):
    return subprocess.run(command, check=True, **kwargs)


def output(command):
    return subprocess.check_output(command, text=True).strip()


def apply_bytes(content, *, force_conflicts=False):
    command = [*KUBECTL, "apply", "--server-side", "--validate=strict"]
    if force_conflicts:
        command.append("--force-conflicts")
    run([*command, "-f", "-"], input=content)


def apply(objects, *, force_conflicts=False):
    payload = {"kind": "List", "apiVersion": "v1", "items": list(objects)}
    apply_bytes(json.dumps(payload).encode(), force_conflicts=force_conflicts)


def config_root():
    return Path(os.environ["POC_CONFIG_ROOT"]).resolve()


def cached_images():
    return {
        ref: image["id"]
        for image in json.loads(output([*NODE, "crictl", "images", "-o", "json"]))["images"]
        for ref in (image.get("repoTags") or []) + (image.get("repoDigests") or [])
    }


def prepare_images(target, cached):
    def pull(ref):
        print(f"[pull] {pulls[ref]} ({ref.split('@')[0]})", flush=True)
        run([*NODE, "crictl", "pull", ref], stdin=subprocess.DEVNULL)

    # CRI normalizes refs to repository@digest. Keep the upstream tag in source for review.
    refs = manifests.image_refs(target)
    if os.environ.get("POC_IMAGES") == "registry":
        refs = images.resolve(refs)
    pulls = {}
    for name, ref in refs.items():
        if "@sha256:" in ref:
            repo, digest = ref.split("@")
            refs[name] = re.sub(r":[^/:]+$", "", repo) + "@" + digest
            if refs[name] not in cached:
                pulls.setdefault(refs[name], name)
        elif ref not in cached:
            sys.exit(f"Missing local image {ref}. Run ./start.sh {target} without POC_PREBUILT.")
    if pulls:
        print(f"Pulling {len(pulls)} missing images into {NAME}", flush=True)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(pull, sorted(pulls)))
    return refs


def portal_notifications(images):
    if "backstage" in images:
        return True
    if "relay" not in images:
        return False
    # A smaller start keeps Backstage, even during a rollout with no ready Pods.
    replicas = output([*workload_kube("backstage"), "get", "deployment/backstage",
                       "--ignore-not-found", "-o", "jsonpath={.spec.replicas}"])
    return replicas not in ("", "0")


def prepare(target):
    # Applying a StatefulSet leaves an existing Deployment free to write to the same volume.
    for name in manifests.GROUPS[target]:
        if manifests.workload_kind(name) == "StatefulSet" and output([
            *workload_kube(name), "get", f"deployment/{name}", "--ignore-not-found", "-o", "name"
        ]):
            sys.exit(f"Deployment {name} still owns the data volume. Run ./stop.sh before starting again.")
    cached = cached_images()
    refs = prepare_images(target, cached)
    apply(manifests.namespaces())
    # With WaitForFirstConsumer a claim binds only after a Pod uses it.
    apply(manifests.claims(target))
    apply(manifests.services())
    access = [
        ROOT / "gateway/config/infrastructure/access.yml",
        ROOT / "eg-extension/config/access.yaml",
        ROOT / "toolbox/config/access.yaml",
        ROOT / "headlamp/config/access.yaml",
    ]
    for service in ("keycloak", "tests"):
        if service in refs:
            access.append(ROOT / service / "config/service-account.yaml")
    if "grouper-worker" in refs:
        access.append(ROOT / "grouper/config/service-account.yaml")
    if "mock-metrics" in refs:
        access.append(ROOT / "mock-metrics/config/access.yaml")
    if "otel-collector" in refs:
        access.extend([ROOT / "otel-collector/config/access.yaml", ROOT / "otel-collector/config/network-policy.yaml"])
    if "vaultwarden" in refs:
        access.append(ROOT / "vaultwarden/config/network-policy.yaml")
    if "relay" in refs:
        access.extend([ROOT / "slack-relay/config/service-account.yaml", ROOT / "slack-relay/config/network-policy.yaml"])
    if "vault" in refs:
        access.extend([ROOT / "vault/config/service-account.yaml", ROOT / "vault/config/network-policy.yaml"])
    apply_bytes(b"\n---\n".join(path.read_bytes() for path in access))
    selector = "app.kubernetes.io/part-of=infra-poc"
    ips = {
        (s["metadata"]["namespace"], s["metadata"]["name"]): s["spec"]["clusterIP"]
        for s in json.loads(output([*KUBECTL, "get", "services", "-A", "-l", selector, "-o", "json"]))["items"]
    }
    lab = {
        "images": refs,
        "portal": portal_notifications(refs),
        "target": target,
        "aliases": manifests.host_aliases(ips),
        "revisions": {ref: cached[ref] for ref in refs.values() if "@sha256:" not in ref},
    }
    pending = STATE.with_suffix(".tmp")
    pending.write_text(json.dumps(lab))
    pending.replace(STATE)


def install_crds(name, content):
    # Wait only for the CRDs from this bundle. The Gateway API bundle also includes admission policies.
    print(f"[{name}] Apply CRDs", flush=True)
    result = subprocess.check_output(
        [*KUBECTL, "apply", "--server-side", "--validate=strict", "-o", "name", "-f", "-"], input=content
    )
    crds = [
        line
        for line in result.decode().splitlines()
        if line.startswith("customresourcedefinition.apiextensions.k8s.io/")
    ]
    if not crds:
        sys.exit(f"No CRDs in {name}")
    run([*KUBECTL, "wait", "--for=condition=Established", *crds, "--timeout=90s"])


def helm(*args, **kwargs):
    binary = upstream.helm(f"linux-{node_arch()}")
    env = [f"KUBECONFIG={KUBECONFIG}", "HELM_PLUGINS=/opt/poc/helm-plugins"]
    run([*EXEC, "env", *env, "/opt/poc/" + binary.name, *args], **kwargs)


def install_chart(name):
    lab = None
    if name == "external-secrets":
        run(
            [
                *KUBECTL, "get", "crd", "externalsecrets.external-secrets.io",
                "passwords.generators.external-secrets.io", "generatorstates.generators.external-secrets.io",
            ],
            stdout=subprocess.DEVNULL,
        )
    elif name == "cert-manager":
        run(
            [*KUBECTL, "get", "crd", "certificates.cert-manager.io", "clusterissuers.cert-manager.io"],
            stdout=subprocess.DEVNULL,
        )
    if name == "envoy-gateway":
        run(
            [*KUBECTL, "get", "crd", "gateways.gateway.networking.k8s.io", "envoyproxies.gateway.envoyproxy.io"],
            stdout=subprocess.DEVNULL,
        )
        eg_extension = manifests.workload_name("eg-extension")
        if STATE.is_file() and output([
            *workload_kube(eg_extension), "get", manifests.workload_ref(eg_extension), "--ignore-not-found", "-o", "name"
        ]):
            lab = json.loads(STATE.read_bytes())
    elif name == "headlamp":
        if not STATE.is_file():
            sys.exit("Initialize the lab with ./poc up dashboards first.")
        lab = json.loads(STATE.read_bytes())
    elif name == "vault":
        lab = json.loads(STATE.read_bytes())
        prepare_openbao()
    elif name == "valkey":
        if not output([*GATEWAY, "get", "secret/valkey-users", "--ignore-not-found", "-o", "name"]):
            sys.exit("Missing valkey-users. Initialize the lab with ./poc up limits first.")
        issue_certificate("valkey/config/certificate.yaml")
    if name == "otel-target-allocator":
        crd = upstream.fetch("podmonitor-crds", upstream.ASSETS / "podmonitors.yaml")
        install_crds("podmonitor-crds", crd.read_bytes())
    if name == "otel-collector":
        install_chart("otel-target-allocator")
        lab = json.loads(STATE.read_bytes()) if STATE.is_file() else None
        values = manifests.chart_values(name, lab, config=config_root())
    else:
        values = manifests.chart_values(name, lab)
    archive = upstream.chart(name)
    print(f"[{name}] Install {archive.name} with Helm", flush=True)
    helm(
        "upgrade",
        "--install",
        name,
        "/opt/poc/" + archive.name,
        "--namespace",
        upstream.CHARTS[name],
        "--reset-values",
        "--skip-crds",
        "--wait=legacy",
        "--timeout=180s",
        "--history-max=2",
        *upstream.chart_flags(name),
        "-f",
        "-",
        input=json.dumps(values).encode(),
    )
    if name == "envoy-gateway" and lab:
        run([*GATEWAY, "wait", "--for=create", "deployment/envoy", "--timeout=180s"])
        run([*GATEWAY, "rollout", "status", "deployment/envoy", "--timeout=180s"])
    if name == "cert-manager":
        install_ca("cert-manager/config/ca.yaml", "poc-ca", "gateway")
    if name == "vault":
        apply_bytes((ROOT / "vault/config/route.yaml").read_bytes())


def prepare_openbao():
    kube = workload_kube("vault")
    run([*kube, "get", "secret/vault-oidc", "-o", "name"], stdout=subprocess.DEVNULL)
    if not output([*kube, "get", "secret/vault-seal", "--ignore-not-found", "-o", "name"]):
        if output([*kube, "get", "pvc/data-vault-0", "--ignore-not-found", "-o", "name"]):
            sys.exit("Restore the original vault-seal Secret for the existing OpenBao volume.")
        secret = manifests.resource("Secret", "vault-seal", namespace="vault", immutable=True,
                                    data={"key": base64.b64encode(secrets.token_bytes(32)).decode()})
        apply([secret])
    ca = output([*KUBECTL, "get", "clustertrustbundle/gateway", "-o", "jsonpath={.spec.trustBundle}"])
    apply([manifests.resource("ConfigMap", "vault-ca", namespace="vault", data={"ca.crt": ca + "\n"})])
    issue_certificate("vault/config/certificate.yaml")


def install_ca(file, issuer, bundle):
    # The chart's startupapicheck hook waits for a working admission webhook.
    # The root and its key live in cert-manager's cluster resource namespace.
    apply_bytes((ROOT / file).read_bytes())
    run(
        [
            *KUBECTL,
            "-n",
            "cert-manager",
            "wait",
            "--for=condition=Ready",
            "issuer/poc-selfsigned",
            "certificate/" + issuer,
            "clusterissuer/" + issuer,
            "--timeout=120s",
        ]
    )
    # Publish only the public self-signed root. Kubernetes validates the CA constraints.
    cm = [*KUBECTL, "-n", "cert-manager"]
    encoded = output([*cm, "get", "secret/" + issuer, "-o", r"jsonpath={.data.tls\.crt}"])
    pem = base64.b64decode(encoded, validate=True).decode("ascii").strip()
    if not re.fullmatch(r"-----BEGIN CERTIFICATE-----[A-Za-z0-9+/=\r\n]+-----END CERTIFICATE-----", pem):
        raise ValueError("Expected one public CA certificate")
    apply(
        [
            {
                "apiVersion": "certificates.k8s.io/v1",
                "kind": "ClusterTrustBundle",
                "metadata": {"name": bundle},
                "spec": {"trustBundle": pem + "\n"},
            }
        ]
    )


def issue_certificate(file):
    certificate = yaml.safe_load((ROOT / file).read_bytes())
    apply([certificate])
    meta = certificate["metadata"]
    run([*KUBECTL, "-n", meta["namespace"], "wait", "--for=condition=Ready", "certificate/" + meta["name"], "--timeout=90s"])


def install(name, *, standalone=False):
    if name in upstream.CHARTS:
        # Lab startup already applies all namespace manifests during prepare().
        if standalone:
            namespaces = {upstream.CHARTS[name]}
            if name == "headlamp":
                namespaces.add(upstream.GATEWAY_NAMESPACE)
            apply(obj for obj in manifests.namespaces() if obj["metadata"]["name"] in namespaces)
        install_chart(name)
    elif name == "external-secrets-crds":
        install_crds(name, upstream.generator_crds())
    elif name in upstream.CRDS:
        source = upstream.fetch(name, upstream.ASSETS / upstream.crd_filename(name))
        install_crds(name, source.read_bytes())
    else:
        sys.exit(f"Unknown component: {name}")


def deploy_rabbitmq():
    apply_bytes((ROOT / "rabbitmq/config/network-policy.yaml").read_bytes())
    issue_certificate("rabbitmq/config/certificate.yaml")
    ca = output([*KUBECTL, "get", "clustertrustbundle/gateway", "-o", "jsonpath={.spec.trustBundle}"]) + "\n"
    apply([manifests.resource("Secret", "rabbitmq-ca", namespace="rabbitmq",
                              data={"ca.crt": base64.b64encode(ca.encode()).decode()})])
    apply(manifests.rabbitmq_operators())
    operators = [*KUBECTL, "-n", "rabbitmq-system"]
    run([
        *operators, "rollout", "status", "deployment/rabbitmq-cluster-operator",
        "deployment/messaging-topology-operator", "--timeout=180s",
    ])
    run([*operators, "wait", "--for=condition=Ready", "certificate/messaging-topology-serving-cert", "--timeout=90s"])
    run([*KUBECTL, "wait", "--for=condition=Established", "crd/rabbitmqclusters.rabbitmq.com", "--timeout=90s"])
    for webhook in ("cluster-operator-webhook-service", "messaging-topology-webhook-service"):
        run([*operators, "wait", "endpointslice", "-l", f"kubernetes.io/service-name={webhook}",
             "--for=jsonpath={.endpoints[?(@.conditions.ready==true)].addresses}", "--timeout=120s"])
    cluster = yaml.safe_load((ROOT / "rabbitmq/config/cluster.yaml").read_bytes())
    kube = [*KUBECTL, "-n", "rabbitmq"]
    pod = cluster["spec"]["override"]["statefulSet"]["spec"]["template"]["spec"]
    lab = json.loads(STATE.read_bytes())
    pod["hostAliases"] = [alias for alias in lab["aliases"] if "sso.poc.localhost" in alias["hostnames"]]
    # Restore the declared spec after a manual edit, just like the lab's workloads.
    apply([cluster], force_conflicts=True)
    generation = output([*kube, "get", "rabbitmqcluster/rabbitmq", "-o", "jsonpath={.metadata.generation}"])
    run([*kube, "wait", "--timeout=240s", f"--for=jsonpath={{.status.observedGeneration}}={generation}",
         "rabbitmqcluster/rabbitmq"])
    run([*kube, "rollout", "status", "statefulset/rabbitmq-server", "--timeout=240s"])
    run([
        *KUBECTL, "-n", "rabbitmq", "wait", "--for=condition=AllReplicasReady",
        "rabbitmqcluster/rabbitmq", "--timeout=240s",
    ])
    wait = [*kube, "wait", "--timeout=120s", "--for=condition=Ready"]
    apply_bytes((ROOT / "rabbitmq/config/vhost.yaml").read_bytes())
    run([*wait, "vhost.rabbitmq.com/world"])
    apply_bytes((ROOT / "rabbitmq/config/failed-queues-policy.yaml").read_bytes())
    run([*wait, "operatorpolicy.rabbitmq.com/failed-notifications"])
    apply_bytes((ROOT / "rabbitmq/config/route.yaml").read_bytes())


def deploy_knative():
    lab = json.loads(STATE.read_bytes())
    serving = lab.get("target") in {"knative", "all"}
    components = list(yaml.safe_load_all((ROOT / "knative/config/components.yaml").read_bytes()))
    if not serving:
        components = [obj for obj in components if obj["kind"] == "KnativeEventing"]
    if "otel-collector" not in lab["images"]:
        components[0]["spec"].pop("config", None)
    install_chart("knative-operator")
    wait = [*KUBECTL, "wait", "--timeout=120s"]
    run([
        *wait, "--for=condition=Established",
        *(f"crd/{obj['kind'].lower()}s.operator.knative.dev" for obj in components),
    ])
    apply(components)
    for obj in components:
        name = obj["metadata"]["name"]
        run([
            *KUBECTL, "-n", name, "wait", "--timeout=300s",
            "--for=condition=Ready", f"{obj['kind'].lower()}/{name}",
        ])
    run([*wait, "--for=condition=Established", "crd/rabbitmqsources.sources.knative.dev"])
    run([
        *wait, "--for=jsonpath={.webhooks[0].clientConfig.caBundle}",
        "validatingwebhookconfiguration/messaging-topology-validating-webhook-configuration",
    ])
    apply_bytes((ROOT / "knative/config/grouper-publisher.yaml").read_bytes())
    run([
        *KUBECTL, "-n", "grouper", "wait", "--timeout=120s", "--for=condition=Ready",
        "user.rabbitmq.com/grouper-events", "permission.rabbitmq.com/grouper-events",
    ])
    if lab["portal"]:
        apply_bytes((ROOT / "rabbitmq/config/portal-publisher.yaml").read_bytes())
        run([
            *KUBECTL, "-n", "portal", "wait", "--timeout=120s", "--for=condition=Ready",
            "user.rabbitmq.com/portal-notifications", "permission.rabbitmq.com/portal-notifications",
        ])
    if serving:
        apply_bytes((ROOT / "knative/config/grouper-events.yaml").read_bytes())
        run([
            *KUBECTL, "-n", "rabbitmq", "wait", "--timeout=240s", "--for=condition=Ready",
            "service.serving.knative.dev/grouper-event-display", "rabbitmqsource/grouper-memberships",
        ])


def prepare_notification_consumer(queue):
    name = queue + "-consumer"
    kube = [*KUBECTL, "-n", "rabbitmq"]
    metadata = {"name": name, "namespace": "rabbitmq"}
    if not output([*kube, "get", f"secret/{name}", "--ignore-not-found", "-o", "name"]):
        # Knative builds the AMQP URL from these fields. Keep the password URL-safe.
        secret = {
            "apiVersion": "v1", "kind": "Secret",
            "metadata": {**metadata, "labels": {"rabbitmq.com/topology-operator": "true"}},
            "stringData": {
                "username": name,
                "password": secrets.token_hex(24),
                # Knative uses the URI scheme to choose AMQPS and the separate port for the actual connection.
                "uri": "https://rabbitmq.rabbitmq.svc.cluster.local",
                "port": "5671",
                "caSecretName": "rabbitmq-ca",
            },
        }
        run([*kube, "create", "-f", "-"], input=json.dumps(secret).encode())
    ref = {"name": "rabbitmq"}
    apply([
        {"apiVersion": "rabbitmq.com/v1beta1", "kind": "User", "metadata": metadata, "spec": {
            "rabbitmqClusterReference": ref, "importCredentialsSecret": {"name": name},
        }},
        {"apiVersion": "rabbitmq.com/v1beta1", "kind": "Permission", "metadata": metadata, "spec": {
            "rabbitmqClusterReference": ref, "userReference": {"name": name}, "vhost": "world",
            "permissions": {"configure": "^$", "write": "^$", "read": f"^{queue}$"},
        }},
    ])
    run([*kube, "wait", "--timeout=120s", "--for=condition=Ready", f"user.rabbitmq.com/{name}",
         f"permission.rabbitmq.com/{name}"])


def deploy_notification_sources():
    lab = json.loads(STATE.read_bytes())
    wait = [*KUBECTL, "-n", "rabbitmq", "wait", "--timeout=120s", "--for=condition=Ready"]
    streams = ["slack"]
    if lab["portal"]:
        streams.append("portal")
    for stream in streams:
        name = "grouper-" + stream
        apply_bytes((ROOT / f"rabbitmq/config/{name}.yaml").read_bytes())
        run([*wait, f"exchange/{name}", f"queue/{name}", f"queue/{name}-failed"])
        run([*wait, f"bindings.rabbitmq.com/{name}"])
        prepare_notification_consumer(name)
        apply_bytes((ROOT / f"knative/config/{stream}-source.yaml").read_bytes())
        # Wait for the new destination to take effect on a warm start as well.
        run([
            *KUBECTL, "-n", "rabbitmq", "wait", "--timeout=120s",
            f"--for=jsonpath={{.status.sinkUri}}=http://relay.portal.svc.cluster.local:8080/{'grouper' if stream == 'slack' else 'workflow'}",
            f"rabbitmqsource/{name}",
        ])
        run([*wait, f"rabbitmqsource/{name}"])
    if "portal" in streams:
        apply_bytes((ROOT / "knative/config/portal-ping.yaml").read_bytes())
        run([*KUBECTL, "-n", "portal", "wait", "--timeout=120s", "--for=condition=Ready", "pingsource/portal-notifications"])


def stop_notification_sources(names):
    if "backstage" not in names and "relay" not in names:
        return
    if not output([*KUBECTL, "get", "crd/rabbitmqsources.sources.knative.dev", "--ignore-not-found", "-o", "name"]):
        return
    sources = ["portal-ping", "portal-source"]
    if "relay" in names:
        sources.append("slack-source")
    # kubectl runs in the node, outside the checkout.
    run([*KUBECTL, "delete", "--ignore-not-found", "--timeout=120s", "-f", "-"],
        input=b"\n---\n".join((ROOT / f"knative/config/{name}.yaml").read_bytes() for name in sources))


def uninstall_charts():
    stop_notification_sources(WORKLOADS)
    # Keep the cluster controllers, CRDs and issuer available across lab restarts.
    for name in upstream.APP_CHARTS:
        if output([*workload_kube(name), "get", "secrets", "-l", f"owner=helm,name={name}", "-o", "name"]):
            helm(
                "uninstall",
                name,
                "--namespace",
                upstream.CHARTS[name],
                "--ignore-not-found",
                "--wait=legacy",
                "--timeout=120s",
            )


def init_api():
    apply_bytes((ROOT / "external-secrets/config/generators.yaml").read_bytes())
    scim_credentials = yaml.safe_load((ROOT / "scimsandbox/config/external-secrets.yaml").read_bytes())["items"]
    apply(scim_credentials)
    run([
        *KUBECTL, "-n", "external-secrets", "wait", "--for=condition=Ready",
        "externalsecret/runtime-keys", "externalsecret/smtp",
        *(f"externalsecret/{item['metadata']['name']}" for item in scim_credentials), "--timeout=90s",
    ])
    issue_certificate("gateway/config/infrastructure/certificate.yml")
    images = json.loads(STATE.read_bytes())["images"]
    if "ad" in images:
        install_ca("ad/config/issuer.yaml", "ad-dc", "ad-dc")
        issue_certificate("ad/config/certificate.yaml")
    if "mailpit" in images:
        issue_certificate("mailpit/config/certificate.yaml")
    crds = [
        ROOT / "portal/config/crds/accesspolicies.yaml",
        ROOT / "portal/config/crds/components.yaml",
        ROOT / "portal/config/crds/scimconnections.yaml",
        ROOT / "gateway/config/crds/gatewayerrorpolicy.yml",
    ]
    install_crds("poc-crds", b"\n---\n".join(path.read_bytes() for path in crds))
    grants = sorted(ROOT.glob("*/config/reference-grant.yaml"))
    apply_bytes(b"\n---\n".join(path.read_bytes() for path in grants))
    if "vaultwarden" in images:
        apply_bytes((ROOT / "vaultwarden/config/route.yaml").read_bytes())
    apply_bytes((ROOT / "aspire/config/otlp.yaml").read_bytes())
    apply_bytes((ROOT / "httpbun/config/traffic-policy.yaml").read_bytes())
    apply_bytes((ROOT / "gateway/config/infrastructure/system.yml").read_bytes())


def configure_api():
    lab = json.loads(STATE.read_text())
    auth = yaml.safe_load((ROOT / "k8s/config/authentication.yaml").read_bytes())
    issuer = auth["jwt"][0]["issuer"]
    issuer["certificateAuthority"] = output([*TOOLBOX, "poc-runtime", "gateway-ca"]) + "\n"
    host = urlsplit(issuer["url"]).hostname
    ip = next(alias["ip"] for alias in lab["aliases"] if host in alias["hostnames"])
    run([*EXEC, "sh", "/opt/poc/issuer.sh", ip, host], input=json.dumps(auth).encode())
    if "mock-metrics" in lab["images"]:
        configure_metrics()


def configure_metrics():
    issue_certificate("mock-metrics/config/certificate.yaml")
    apply_bytes((ROOT / "mock-metrics/config/origins.yaml").read_bytes())
    metrics = workload_kube("mock-metrics")
    run([*metrics, "wait", "--for=condition=Ready", "pod/origin-a", "pod/origin-b", "--timeout=90s"])
    pool = {
        pod["metadata"]["name"]: pod["metadata"]["uid"]
        for pod in json.loads(
            output([*metrics, "get", "pods", "-l", "app.kubernetes.io/name=shedding-origin", "-o", "json"])
        )["items"]
    }
    data = json.loads(
        output([*KUBECTL, "-n", "kube-system", "get", "configmap", "extension-apiserver-authentication", "-o", "json"])
    )["data"]
    data = {
        "ca.crt": data["requestheader-client-ca-file"],
        "allowed-names.json": data["requestheader-allowed-names"],
        "pool.json": json.dumps(pool),
    }
    apply([manifests.resource("ConfigMap", "metrics-proxy-ca", namespace="mock-metrics", data=data)])


def register_metrics():
    # Publish discovery only after the backing Deployment accepts requests.
    apply_bytes((ROOT / "mock-metrics/config/api.yaml").read_bytes())
    run([*KUBECTL, "wait", "--for=jsonpath={.spec.caBundle}", "apiservice/v1beta1.metrics.k8s.io", "--timeout=90s"])
    run([*KUBECTL, "wait", "--for=condition=Available", "apiservice/v1beta1.metrics.k8s.io", "--timeout=90s"])


def bind_runtime_volumes(workload):
    # An immediate exec (seed, reconcile) must see newly published data even on a warm start.
    # Pin just the resource versions. File-backed public ConfigMaps already have a checksum.
    template = workload["spec"]["template"]
    refs = set()
    for container in template["spec"]["containers"]:
        refs.update("secret/" + source["secretRef"]["name"]
                    for source in container.get("envFrom", []) if "secretRef" in source)
    for volume in template["spec"]["volumes"]:
        for source in volume.get("projected", {}).get("sources", [volume]):
            if "secret" in source:
                secret = source["secret"]
                refs.add("secret/" + (secret.get("secretName") or secret["name"]))
            if "configMap" in source:
                name = source["configMap"]["name"]
                if name not in manifests.CONFIG_SOURCES and name != "kube-root-ca.crt":
                    refs.add("configmap/" + name)
    if refs:
        namespace = workload["metadata"]["namespace"]
        versions = output([
            *KUBECTL, "-n", namespace, "get", *sorted(refs),
            "--no-headers", "-o", "custom-columns=VERSION:.metadata.resourceVersion",
        ])
        template["metadata"].setdefault("annotations", {})["poc.localhost/runtime-versions"] = ",".join(versions.split())


def deploy(args):
    lab = json.loads(STATE.read_text())
    names = list(args.names)
    managed = []
    if "rls" in names:
        names.remove("rls")
        managed.append("rls")
    config = config_root()
    dependencies, workloads = [], []
    for name in names:
        directory = name == "grouper-worker" and os.getenv("POC_GROUPER_LOADER") == "directory"
        *generated, workload = manifests.workload(name, lab, config, credentials=os.environ, directory=directory)
        bind_runtime_volumes(workload)
        dependencies.extend(generated)
        workloads.append(workload)
    if dependencies:
        apply(dependencies)
    if workloads:
        # Restarting the lab restores its declared Deployment and StatefulSet fields.
        apply(workloads, force_conflicts=True)
    if args.wait:
        for name in managed:
            run([*workload_kube(name), "wait", "--for=create", manifests.workload_ref(name), f"--timeout={args.timeout}s"])
        if managed:
            # EG does not reset a Deployment scaled to zero by ./poc stop limits.
            scale("start", managed)
        wait_for_workloads(names + managed, args.timeout)
    if "mock-metrics" in names:
        register_metrics()


def verify():
    lab = json.loads(STATE.read_text())
    target, required = lab["target"], list(lab["images"])
    wait_for_workloads(required, 90)
    workloads = []
    for namespace, group in manifests.by_namespace(required).items():
        refs = [manifests.workload_ref(name) for name in group]
        result = json.loads(output([*KUBECTL, "-n", namespace, "get", *refs, "-o", "json"]))
        workloads.extend(result.get("items", [result]))
    ready = {
        d["metadata"]["name"]
        for d in workloads
        if d["status"].get("observedGeneration") == d["metadata"]["generation"]
        and d["status"].get("updatedReplicas") == d["status"].get("availableReplicas") == 1
    }
    missing = set(required) - ready
    if missing:
        sys.exit("Workloads not ready: " + ", ".join(sorted(missing)))
    if "envoy" in required:
        conditions = ["--for=condition=Accepted", "--for=condition=Programmed"]
        run(
            [*GATEWAY, "wait", "gateway/example", *conditions, "--timeout=90s"],
            stdout=subprocess.DEVNULL,
        )
        gateway = json.loads(output([*GATEWAY, "get", "gateway/example", "-o", "json"]))
        address = output([*GATEWAY, "get", "service/envoy", "-o", "jsonpath={.spec.clusterIP}"])
        if address not in {item["value"] for item in gateway["status"].get("addresses", [])}:
            sys.exit("Gateway address does not match the managed Envoy Service")
        for workload in workloads:
            name = workload["metadata"]["name"]
            pod = workload["spec"]["template"]
            if name in upstream.CHARTS and workload["metadata"]["labels"].get(manifests.MANAGED_BY) != "Helm":
                sys.exit(f"Expected Helm to manage {name}")
            if name in {"envoy", "rls"} and pod["metadata"]["labels"].get(manifests.MANAGED_BY) != "envoy-gateway":
                sys.exit(f"Expected Envoy Gateway to manage {name}")
            if name == "envoy":
                owners = workload["metadata"].get("ownerReferences", [])
                if not any(o["kind"] == "Gateway" and o["uid"] == gateway["metadata"]["uid"] for o in owners):
                    sys.exit("Expected Gateway/example to own the proxy in GatewayNamespace mode")
            if any(k.startswith("prometheus.io/") for k in (pod["metadata"].get("annotations") or {})):
                sys.exit(f"Unexpected Prometheus discovery annotation on {name}")
            actual = pod["spec"]["containers"][0]["image"]
            if actual.split("@")[-1] != lab["images"][name].split("@")[-1]:
                sys.exit(f"Unexpected image for {name}")
    print(f"Ready: {len(required)} required workloads ({target})")


def execute(args):
    env, user = {}, None
    tty = sys.stdin.isatty() and sys.stdout.isatty()
    while args and args[0].startswith("-"):
        flag = args.pop(0)
        if flag == "-e" and args:
            key, sep, value = args.pop(0).partition("=")
            if not re.fullmatch("[A-Za-z_][A-Za-z0-9_]*", key):
                sys.exit("Invalid environment variable name")
            if not sep and key not in os.environ:
                sys.exit(f"Missing environment variable {key}")
            env[key] = value if sep else os.environ[key]
        elif flag == "--user" and args:
            user = args.pop(0)
        elif flag == "-T":
            tty = False
        else:
            sys.exit(f"Unsupported exec option {flag}")
    name = manifests.workload_name(args.pop(0)) if args else ""
    if not args or name not in WORKLOADS:
        sys.exit("Usage: ./poc exec SERVICE COMMAND [ARG...]")
    cmd = [*workload_kube(name), "exec", "-i", manifests.workload_ref(name), "-c", name, "--"]
    if tty and not env:
        # Both the node and kubectl need a terminal for an interactive shell.
        cmd = ["-it" if arg == "-i" else arg for arg in cmd]
    if user:
        if name != "toolbox" or user not in ("10001:10001", "nobody"):
            sys.exit("Unknown Toolbox identity")
        uid = "65534" if user == "nobody" else "10001"
        cmd.extend(["setpriv", f"--reuid={uid}", f"--regid={uid}", "--clear-groups"])
    if env:
        # Keep environment data (including credentials and multiline test inputs)
        # out of exec URLs. The script reads only the framed prefix before exec.
        read_env = """
        while IFS= read -r line && [ -n "$line" ]; do
            value=$(printf %s "${line#*=}" | base64 -d && printf .)
            export "${line%%=*}=${value%.}"
        done
        exec "$@"
        """
        prefix = b"".join(k.encode() + b"=" + base64.b64encode(v.encode()) + b"\n" for k, v in env.items())
        body = b"" if sys.stdin.isatty() else sys.stdin.buffer.read()
        run([*cmd, "sh", "-ec", read_env, "env", *args], input=prefix + b"\n" + body)
        return
    os.execvp(cmd[0], [*cmd, *args])


def scale(action, names):
    if not names or set(names) - WORKLOADS:
        sys.exit("Specify one or more lab workloads")
    if action == "stop":
        stop_notification_sources(names)
        # A running controller can immediately restore the proxy's replica count.
        names = sorted(names, key=lambda name: name != "envoy-gateway")
    for name in names:
        ref = manifests.workload_ref(name)
        kube = workload_kube(name)
        workload = output([*kube, "get", ref, "--ignore-not-found", "-o", "json"])
        if workload:
            spec = json.loads(workload)["spec"]
            if action == "start" and spec.get("replicas", 1) != 0:
                continue
            run([*kube, "scale", ref, "--replicas=" + ("1" if action == "start" else "0")])
            if action == "stop":
                labels = spec["selector"]["matchLabels"]
                selector = ",".join(f"{key}={value}" for key, value in labels.items())
                run([*kube, "wait", "--for=delete", "pod", "-l", selector, "--timeout=120s"])


def main(action, *args):
    if action == "exec":
        execute(list(args))
    elif action == "kubectl":
        os.execvp(KUBECTL[0], KUBECTL + list(args))
    elif action == "prepare":
        prepare(*args)
    elif action == "install":
        parser = argparse.ArgumentParser()
        parser.add_argument("name")
        parser.add_argument("--standalone", action="store_true")
        options = parser.parse_args(args)
        install(options.name, standalone=options.standalone)
    elif action == "deploy-rabbitmq":
        deploy_rabbitmq()
    elif action == "deploy-knative":
        deploy_knative()
    elif action == "deploy-notification-sources":
        deploy_notification_sources()
    elif action == "init-api":
        init_api()
    elif action == "configure-api":
        configure_api()
    elif action == "uninstall-charts":
        uninstall_charts()
    elif action == "helm":
        helm(*args, *(["--all-namespaces"] if args == ("list",) else []))
    elif action == "verify":
        verify()
    elif action == "deploy":
        parser = argparse.ArgumentParser()
        parser.add_argument("--wait", action="store_true")
        parser.add_argument("--timeout", type=int, default=240)
        parser.add_argument(
            "names",
            nargs="+",
            type=manifests.workload_name,
            choices=sorted(set(manifests.GROUPS["all"]) - set(upstream.CHARTS)),
        )
        deploy(parser.parse_args(args))
    elif action == "running":
        name = manifests.workload_name(args[0])
        ready = output(
            [
                *workload_kube(name),
                "get",
                manifests.workload_ref(name),
                "--ignore-not-found",
                "-o",
                "jsonpath={.status.readyReplicas}",
            ]
        )
        if ready == "1":
            print(args[0])
    elif action in ("start", "stop"):
        scale(action, [manifests.workload_name(name) for name in args])
    else:
        sys.exit(f"Unknown Kubernetes operation: {action}")


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
