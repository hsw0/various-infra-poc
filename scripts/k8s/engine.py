#!/usr/bin/env python3
"""Manage only this checkout's Kubernetes node, without using a host kubeconfig."""

import base64
import json
import os
import re
import secrets
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path.insert(0, str(ROOT))

from bootstrap import permissions
from scripts.k8s import flux, images, manifests, plan, upstream
from scripts.k8s.runtime import EXEC, KUBECONFIG, KUBECTL, NODE, STATE, STATE_DIR, node_arch

GATEWAY = [*KUBECTL, "-n", upstream.GATEWAY_NAMESPACE]
TOOLBOX = [*KUBECTL, "-n", "toolbox", "exec", "deployment/toolbox", "--"]
WORKLOADS = {*manifests.GROUPS["all"], "envoy", "otel-target-allocator"}
JOBS = {
    "catalog": "toolbox/config/init-catalog.yaml",
    "promote": "toolbox/config/init-catalog.yaml",
    "directory": "ad/config/init-directory.yaml",
    "database": "postgres/config/init-database.yaml",
    "scim": "postgres/config/init-database.yaml",
    "workflows": "postgres/config/init-database.yaml",
}


def workload_kube(name):
    return [*KUBECTL, "-n", manifests.namespace_for(name)]


def wait_for_workloads(names):
    for namespace, group in manifests.by_namespace(names).items():
        # A slow JVM can still be making progress after the default eight-minute wait.
        timeout = 480
        for name in group:
            if name in manifests.WORKLOAD_FILES:
                timeout = max(timeout, manifests.template(name)["spec"].get("progressDeadlineSeconds", 0))
        run([*KUBECTL, "-n", namespace, "rollout", "status",
             *map(manifests.workload_ref, group), f"--timeout={timeout}s"])


def run(command, **kwargs):
    return subprocess.run(command, check=True, **kwargs)


def output(command):
    return subprocess.check_output(command, text=True).strip()


def prepare_images(target):
    refs = manifests.image_refs(target)
    if os.environ.get("POC_IMAGES") == "registry":
        refs = images.resolve(refs)
    # A local rebuild can change the image without changing its tag.
    local = {ref for ref in refs.values() if ref.startswith("localhost/")}
    cache = json.loads(output([*NODE, "crictl", "images", "-o", "json"]))["images"]
    revisions = {tag: img["id"] for img in cache for tag in img.get("repoTags") or [] if tag in local}
    if missing := local - revisions.keys():
        sys.exit(f"Missing local image {min(missing)}. Run ./start.sh {target} without POC_PREBUILT.")
    # A Pod cannot start pulling until its Secret and ConfigMap volumes mount.
    # CRI omits the tag from repoDigests even for image:tag@sha256 references.
    cached = {digest for img in cache for digest in img.get("repoDigests") or []}
    pinned = {re.sub(r":[^/:@]+@", "@", ref) for ref in refs.values() if "@sha256:" in ref}

    def pull(ref):
        print(f"[pull] {ref.split('@')[0]}", flush=True)
        run([*NODE, "crictl", "pull", ref], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(pull, sorted(pinned - cached)))
    return refs, revisions


def portal_notifications(images):
    # A smaller start keeps the portal sources until Backstage is explicitly stopped.
    return "backstage" in images or ("relay" in images and bool(
        flux.git("ls-tree", "--name-only", "HEAD", "--", "sync/portal-notifications.yaml")))


def prepare(target):
    # Applying a StatefulSet leaves an existing Deployment free to write to the same volume.
    workloads = manifests.GROUPS[target]
    for name in workloads:
        if manifests.workload_kind(name) == "StatefulSet" and output([
            *workload_kube(name), "get", f"deployment/{name}", "--ignore-not-found", "-o", "name"
        ]):
            sys.exit(f"Deployment {name} still owns the data volume. Run ./stop.sh before starting again.")
    refs, revisions = prepare_images(target)
    files = plan.foundation(target)
    config = Path(os.environ["POC_CONFIG_ROOT"]).resolve()
    files.update(flux.remove(["configuration"]))
    files.update(plan.configuration(config))
    if target != "toolbox":
        for name in upstream.CRDS:
            files.update(crds(name))
        if "otel-collector" in workloads:
            files.update(crds("podmonitor-crds"))
        paths = sorted((ROOT / "portal/config/crds").glob("*.yaml")) + [ROOT / "gateway/config/crds/gatewayerrorpolicy.yml"]
        files.update(flux.group("crds", flux.read(*paths), prune=False, file="portal-and-gateway"))
        for name in ("cert-manager", "external-secrets"):
            files.update(flux.release(name, manifests.chart_values(name, None)))
    # Resolve the first Secret versions before stamping Pod templates. Otherwise a
    # second start needlessly restarts Postgres and AD as their inputs go from "-" to present.
    prerequisites = ["foundation", "configuration"]
    if target != "toolbox":
        prerequisites.extend(["certificates", "application-secrets"])
    flux.publish(files, wait_for=prerequisites)
    selector = "app.kubernetes.io/part-of=infra-poc"
    ips = {
        (s["metadata"]["namespace"], s["metadata"]["name"]): s["spec"]["clusterIP"]
        for s in json.loads(output([*KUBECTL, "get", "services", "-A", "-l", selector, "-o", "json"]))["items"]
    }
    lab = {
        "images": refs,
        "portal": portal_notifications(refs),
        "run_id": secrets.token_hex(5),
        "target": target,
        "aliases": manifests.host_aliases(ips),
        "revisions": revisions,
    }
    if "vault" in workloads:
        # Generate the immutable seal before the StatefulSet can claim a new volume.
        prepare_openbao()
    if "grouper-worker" in workloads:
        ready = output([*KUBECTL, "-n", "grouper", "get", "deploy/grouper-worker", "deploy/grouper-web",
                        "--ignore-not-found", "-o", "jsonpath={.items[*].status.readyReplicas}"])
        lab["directory"] = ready != "1 1"
    # Publish first-time consumers with their actual input versions in wire_runtime.
    unbound = []
    files = plan.applications(lab, config, runtime_versions(), unbound=unbound)
    wait_for = ["toolbox"]
    if target != "toolbox":
        bundles, ca = trust()
        files.update(bundles)
        wait_for.append("trust")
        source = os.environ.get("PORTAL_CATALOG_SOURCE", "file")
        if source == "file":
            # Reject duplicate keys before the YAML-to-JSON conversion.
            permissions.load(config / "portal/config/permissions.yaml")
            catalog = flux.read(*(config / f"portal/config/{name}.yaml"
                                  for name in ("components", "permissions", "scim-connections")))
            files.update(flux.group("catalog", catalog, prune=False))
            wait_for.append("catalog")
        elif source == "cluster":
            # Stop managing the editable input CRs. The approved output still belongs to Flux.
            files.update(flux.remove(["catalog"]))
        else:
            sys.exit("PORTAL_CATALOG_SOURCE must be file or cluster")
    if "relay" in workloads:
        files.update(plan.messaging(lab))
    lab["groups"] = unbound + [Path(path).stem for path in files if path.startswith("sync/") and files[path]]
    flux.publish(files, wait_for=wait_for)
    if target != "toolbox":
        (STATE_DIR / "ca.pem").write_text(ca)
        configure_api(lab["aliases"], ca)
    save(lab)


def save(lab):
    pending = STATE.with_suffix(".tmp")
    pending.write_text(json.dumps(lab))
    pending.replace(STATE)


def crds(name):
    if name == "external-secrets-crds":
        content = upstream.generator_crds()
    else:
        content = upstream.fetch(name, upstream.ASSETS / upstream.crd_filename(name)).read_bytes()
    # Keep the verified upstream YAML intact, including Gateway admission policies.
    return flux.group("crds", content, prune=False, file=name)


def helm(*args, **kwargs):
    binary = upstream.helm(f"linux-{node_arch()}")
    env = [f"KUBECONFIG={KUBECONFIG}", "HELM_PLUGINS=/opt/poc/helm-plugins"]
    run([*EXEC, "env", *env, "/opt/poc/" + binary.name, *args], **kwargs)


def prepare_openbao():
    kube = workload_kube("vault")
    if not output([*kube, "get", "secret/vault-seal", "--ignore-not-found", "-o", "name"]):
        if output([*kube, "get", "pvc/data-vault-0", "--ignore-not-found", "-o", "name"]):
            sys.exit("Restore the original vault-seal Secret for the existing OpenBao volume.")
        secret = manifests.resource("Secret", "vault-seal", namespace="vault", immutable=True,
                                    data={"key": base64.b64encode(secrets.token_bytes(32)).decode()})
        run([*kube, "create", "-f", "-"], input=json.dumps(secret).encode())


def public_ca(issuer, bundle):
    # Publish only the public self-signed root. Kubernetes validates the CA constraints.
    cm = [*KUBECTL, "-n", "cert-manager"]
    encoded = output([*cm, "get", "secret/" + issuer, "-o", r"jsonpath={.data.tls\.crt}"])
    pem = base64.b64decode(encoded, validate=True).decode("ascii").strip()
    if not re.fullmatch(r"-----BEGIN CERTIFICATE-----[A-Za-z0-9+/=\r\n]+-----END CERTIFICATE-----", pem):
        raise ValueError("Expected one public CA certificate")
    return {
        "apiVersion": "certificates.k8s.io/v1",
        "kind": "ClusterTrustBundle",
        "metadata": {"name": bundle},
        "spec": {"trustBundle": pem + "\n"},
    }


def install(name):
    """Standalone installs use the same source and ownership as a full startup."""
    if name in upstream.CRDS:
        flux.publish(crds(name))
        return
    if name not in upstream.CHARTS:
        sys.exit(f"Unknown component: {name}")
    lab = json.loads(STATE.read_bytes()) if STATE.is_file() else None
    if name == "headlamp" and (not lab or not flux.git("ls-tree", "--name-only", "HEAD", "--", "sync/keycloak.yaml")):
        sys.exit("Initialize Keycloak with ./start.sh dashboards first.")
    if name == "valkey":
        required = ("secret/valkey-users", "persistentvolumeclaim/valkey-data")
        found = output([*GATEWAY, "get", *required, "--ignore-not-found", "-o", "name"]).splitlines()
        if missing := set(required) - set(found):
            sys.exit(f"Missing {', '.join(sorted(missing))}. Run ./start.sh limits first.")
    if name == "envoy-gateway" and lab and "custom-extension" not in lab["images"]:
        lab = None
    flux.publish(flux.release(name, manifests.chart_values(name, lab)))
    flux.wait_releases(name)
    if name == "cert-manager":
        flux.publish(plan.certificates())
        bundles, _ = trust()
        flux.publish(bundles)


def remove_workloads():
    # Keep the issuer, CRDs, generated credentials and persistent storage across node restarts.
    if (flux.REPO / "HEAD").is_file():
        groups = [*manifests.WORKLOAD_FILES, *upstream.APP_CHARTS, "origins", "metrics-api", "init-grouper",
                  "slack-notifications", "portal-notifications", *("init-" + stage for stage in JOBS)]
        files = flux.remove(groups)
        if files:
            flux.publish(files, wait_for=[])
            for kind, names in (("Kustomization", groups), ("HelmRelease", upstream.APP_CHARTS)):
                refs = [name for name in names if f"sync/{name}.yaml" in files]
                if refs:
                    run([*KUBECTL, "wait", "--for=delete", "-f", "-", "--timeout=300s"],
                        input=flux.targets(kind, refs))


def trust():
    # cert-manager owns private keys. Only the public part can be published after issuance.
    ca = public_ca("poc-ca", "gateway")
    pem = ca["spec"]["trustBundle"]
    return flux.group("trust", [
        ca, public_ca("ad-dc", "ad-dc"),
        manifests.resource("ConfigMap", "local-idp-ca", namespace="poc-gateway", data={"ca.crt": pem}),
        manifests.resource("ConfigMap", "vault-ca", namespace="vault", data={"ca.crt": pem}),
        # The RabbitMQ operator expects the public CA in a Secret, separate from the broker key.
        manifests.resource("Secret", "rabbitmq-ca", namespace="rabbitmq", data={"ca.crt": "${GATEWAY_CA}"}),
    ], postBuild={"substitute": {"GATEWAY_CA": base64.b64encode(pem.encode()).decode()}}), pem


def configure_api(aliases, ca):
    auth = yaml.safe_load((ROOT / "k8s/config/authentication.yaml").read_bytes())
    issuer = auth["jwt"][0]["issuer"]
    issuer.update(url=flux.ENDPOINTS["OIDC_ISSUER"], certificateAuthority=ca)
    host = urlsplit(issuer["url"]).hostname
    ip = next(alias["ip"] for alias in aliases if host in alias["hostnames"])
    run([*EXEC, "sh", "/opt/poc/issuer.sh", ip, host], input=json.dumps(auth).encode())


def configure_metrics():
    flux.wait("origins")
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
    return manifests.resource("ConfigMap", "metrics-proxy-ca", namespace="mock-metrics", data=data)


def runtime_versions():
    # Return only metadata from the node. Never send Secret data to the Git renderer.
    columns = "custom-columns=NS:.metadata.namespace,KIND:.kind,NAME:.metadata.name,VERSION:.metadata.resourceVersion"
    rows = output([*KUBECTL, "get", "secrets,configmaps", "-A", "--no-headers", "-o", columns])
    return {(ns, kind, name): version for ns, kind, name, version in (line.split() for line in rows.splitlines())}


def refresh(lab, names, *, initialize_grouper=False):
    if not names:
        return
    versions = runtime_versions()
    files = {}
    if initialize_grouper:
        files.update(plan.grouper_init(lab))
    elif "grouper-worker" in names:
        # A deleted Job must not rerun the seed once the scheduler is active.
        files.update(flux.remove(["init-grouper"]))
    for name in names:
        if initialize_grouper and name in ("grouper-worker", "grouper-web"):
            continue
        files.update(plan.workload(name, lab, versions))
    flux.publish(files, wait_for=["init-grouper"] if initialize_grouper else None)


def renew_clients(catalog):
    kube = [*KUBECTL, "-n", "external-secrets"]
    refs = ["externalsecret/" + name for _, name, policy in plan.oidc_clients(catalog) if policy == "OnChange"]

    def versions():
        return output([*kube, "get", *refs, "-o", "custom-columns=V:.status.syncedResourceVersion",
                       "--no-headers"]).splitlines()

    previous = versions()
    run([*kube, "annotate", "--overwrite", *refs, f"force-sync={time.time_ns()}"])
    # Ready can still describe the previous key just after the annotation changes.
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if all(new != old for new, old in zip(versions(), previous, strict=True)):
            flux.reconcile_now("Kustomization", ["catalog-secrets"], 90)
            return
        time.sleep(1)
    sys.exit("ESO did not renew all requested OIDC credentials")


def provision(*stages):
    files = {}
    for stage in stages:
        if stage in {"catalog", "promote"}:
            catalog = json.loads(output([*TOOLBOX, "poc-runtime", "permissions"]))
            files.update(plan.catalog_secrets(catalog))
            dependency = "catalog-secrets"
        else:
            dependency = "ad" if stage == "directory" else "postgres"
        # A new name reruns the Job only on explicit startup.
        files.update(flux.group("init-" + stage, flux.read(JOBS[stage]), wait=True,
                                depends=(dependency,),
                                postBuild={
                                    "substituteFrom": [{"kind": "ConfigMap", "name": "bootstrap-settings"}],
                                    "substitute": {"STAGE": stage, "RUN_ID": secrets.token_hex(5)},
                                }))
    flux.publish(files)
    if "catalog" in stages and os.getenv("RENEW_POC_KEYS") == "1":
        renew_clients(catalog)


def wire_runtime(*, promoted=False, initialize_grouper=False):
    lab = json.loads(STATE.read_text())
    names = [name for name in manifests.GROUPS[lab["target"]] if name in manifests.WORKLOAD_FILES]
    files = {}
    if not promoted and "mock-metrics" in names:
        files.update(flux.group("runtime", [configure_metrics()], file="metrics"))
    # Only read the named public outputs. The same volume also contains private keys.
    path = "/var/lib/poc/kube/"
    maps = {"keycloak-catalog": "keycloak", "grouper-catalog": "grouper",
            "notifications": "portal", "backstage-catalog": "portal"}
    public = json.loads(output([*TOOLBOX, "jq", "-s", ".", *(path + "configmap-" + key + ".json" for key in maps)]))
    for name, obj in zip(maps, public, strict=True):
        if obj["kind"] != "ConfigMap" or obj["metadata"]["name"] != name or obj["metadata"]["namespace"] != maps[name]:
            raise ValueError(f"Unexpected catalog ConfigMap: {name}")
    jwks = output([*TOOLBOX, "cat", path + "jwks.json"])
    public.append(manifests.resource("ConfigMap", "shedding-jwks", namespace="poc-gateway", data={"jwks": jwks}))
    routes = list(yaml.safe_load_all(output([*TOOLBOX, "cat", path + "tools.yaml"])))
    for obj in routes:
        if obj["kind"] not in {"HTTPRoute", "SecurityPolicy", "EnvoyExtensionPolicy"} or obj["metadata"]["namespace"] != "poc-gateway":
            raise ValueError("Unexpected generated Gateway policy")
    files.update(flux.group("runtime", public, file="catalog"))
    files.update(flux.group("tool-routes", routes))
    flux.publish(files)
    refresh(lab, names, initialize_grouper=initialize_grouper)


def enable_provisioning():
    lab = json.loads(STATE.read_text())
    lab["directory"] = False
    refresh(lab, ["grouper-worker", "grouper-web"])
    save(lab)


def wait_services(*names):
    names = [manifests.workload_name(name) for name in names]
    flux.wait(*names)
    wait_for_workloads(names)


def verify():
    lab = json.loads(STATE.read_text())
    target = lab["target"]
    required = list(manifests.GROUPS[target])
    if "envoy-gateway" in required:
        required.append("envoy")
    flux.wait(*lab["groups"])
    charts = [name for name in lab["groups"] if name in upstream.CHARTS]
    if charts:
        flux.wait_releases(*charts)
    for name in ("envoy", "rls"):
        if name in required:
            run([*workload_kube(name), "wait", "--for=create", manifests.workload_ref(name), "--timeout=180s"])
    if "rls" in required:
        # Envoy Gateway doesn't restore a replica count set by ./stop.sh limits.
        scale("start", ["rls"])
    wait_for_workloads(required)
    # rollout status also succeeds for a scaled-down Deployment. Read only the
    # desired image and readiness columns, without pulling container env data.
    columns = ("custom-columns=NS:.metadata.namespace,NAME:.metadata.name,READY:.status.readyReplicas,"
               "IMAGE:.spec.template.spec.containers[0].image")
    rows = output([*KUBECTL, "get", "deploy,sts", "-A", "--no-headers", "-o", columns])
    ready = {(ns, name): image.split("@")[-1] for ns, name, count, image in
             (line.split() for line in rows.splitlines()) if count == "1"}
    for name in required:
        actual = ready.get((manifests.namespace_for(name), name))
        if not actual:
            sys.exit(f"Expected one ready replica of {name}")
        if name in lab["images"] and actual != lab["images"][name].split("@")[-1]:
            sys.exit(f"Unexpected image for {name}")
    if "envoy" in required:
        run([*GATEWAY, "wait", "gateway/example", "--for=condition=Accepted",
             "--for=condition=Programmed", "--timeout=90s"])
        gateway = json.loads(output([*GATEWAY, "get", "gateway/example", "-o", "json"]))
        address = output([*GATEWAY, "get", "service/envoy", "-o", "jsonpath={.spec.clusterIP}"])
        if address not in {a["value"] for a in gateway["status"].get("addresses", [])}:
            sys.exit("Gateway address does not match the managed Envoy Service")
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
    # Let kubectl pick the workload's default container. Chart and container names can differ.
    cmd = [*workload_kube(name), "exec", "-i", manifests.workload_ref(name), "--"]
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
    managed = []
    if (flux.REPO / "HEAD").is_file():
        managed = flux.replicas(names, 0 if action == "stop" else 1)
    if action == "stop":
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
            if name not in managed or name in upstream.APP_CHARTS:
                run([*kube, "scale", ref, "--replicas=" + ("1" if action == "start" else "0")])
            if action == "stop":
                labels = spec["selector"]["matchLabels"]
                selector = ",".join(f"{key}={value}" for key, value in labels.items())
                run([*kube, "wait", "--for=delete", "pod", "-l", selector, "--timeout=120s"])


def main(action, *args):
    operations = {
        "prepare": prepare, "provision": provision, "install": install, "wait": wait_services,
        "verify": verify,
        "enable-provisioning": enable_provisioning, "remove-workloads": remove_workloads,
    }
    if action in operations:
        operations[action](*args)
    elif action == "exec":
        execute(list(args))
    elif action == "kubectl":
        os.execvp(KUBECTL[0], KUBECTL + list(args))
    elif action == "helm":
        helm(*args, *(["--all-namespaces"] if args == ("list",) else []))
    elif action == "wire-runtime":
        wire_runtime(promoted=args == ("--catalog-only",), initialize_grouper=args == ("--init-grouper",))
    elif action == "running":
        name = manifests.workload_name(args[0])
        if output([*workload_kube(name), "get", manifests.workload_ref(name),
                   "--ignore-not-found", "-o", "jsonpath={.status.readyReplicas}"]) == "1":
            print(args[0])
    elif action in ("start", "stop"):
        scale(action, list(map(manifests.workload_name, args)))
    else:
        sys.exit(f"Unknown Kubernetes operation: {action}")


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
