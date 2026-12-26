"""Publish this checkout's public deployment inputs to the node's read-only Git server."""

import fcntl
import json
import os
import re
import subprocess
import tempfile
import time
from functools import cache
from pathlib import Path

import yaml

from . import manifests as inputs, upstream
from .runtime import ASSETS, KUBECTL, ROOT, STATE_DIR

CONFIG = ROOT / "flux/config"
ENDPOINTS = yaml.safe_load((ROOT / "k8s/config/endpoints.yaml").read_bytes())
REPO = ASSETS / "infra.git"
CONTROLLERS = upstream.PINS["flux"]["controllers"]
REQUEST = "reconcile.fluxcd.io/requestedAt"
ORIGIN_BUDGETS = {"origin-a": "500m", "origin-b": "1000m"}
# Match the worker's rollout deadline and the realm Job's active deadline.
HEALTH_MINUTES = {"init-grouper": 20, "grouper-worker": 20, "keycloak": 30}
# Keep the same dependency for workloads, operators and standalone chart updates.
# The Gateway serves discovery and the Grouper worker prepares AD identities first.
WORLD_CLIENTS = {"aspire-dashboard", "backstage", "grouper-web", "headlamp", "rabbitmq",
                 "relay", "scim-server-ui-spring", "vault", "vaultwarden"}


@cache
def namespace(name):
    if name == "flux-system":
        return name
    if name in inputs.WORKLOAD_FILES or name in upstream.CHARTS:
        return inputs.namespace_for(name)
    if name in {"generators", "application-secrets", "catalog-generators", "catalog-secrets"}:
        return "external-secrets"
    if name in {"trust", "certificates"}:
        return "cert-manager"
    if name in {"gateway", "tool-routes"}:
        return upstream.GATEWAY_NAMESPACE
    if name in ORIGIN_BUDGETS or name == "metrics-api":
        return "mock-metrics"
    if name in {"catalog", "slack-notifications", "portal-notifications", "runtime"}:
        return "portal"
    if name == "rabbitmq-operators":
        return "rabbitmq-system"
    if name.startswith("rabbitmq") or name == "event-display":
        return "rabbitmq"
    if name == "knative":
        return "knative-operator"
    if name == "init-grouper":
        return "grouper"
    if name.startswith("init-"):
        return "toolbox"
    return "gitops"


def directory(name):
    return f"resources/{namespace(name)}/{name}"


def controllers():
    """Keep just the controllers used here from the pinned upstream distribution."""
    for obj in read(upstream.fetch("flux")):
        meta = obj["metadata"]
        component = meta["labels"].get("app.kubernetes.io/component")
        if component and component not in CONTROLLERS:
            continue
        meta["labels"]["app.kubernetes.io/version"] = upstream.PINS["flux"]["version"]
        if obj["kind"] == "ClusterRoleBinding":
            obj["subjects"] = [s for s in obj["subjects"] if s["name"] in CONTROLLERS]
        if obj["kind"] == "NetworkPolicy":
            if meta["name"] == "allow-webhooks":
                continue
            # The upstream namespace-wide allow rules must not select the Git server.
            obj["spec"]["podSelector"] = {"matchLabels": {"app.kubernetes.io/part-of": "flux"}}
        if obj["kind"] == "Deployment":
            obj["spec"]["revisionHistoryLimit"] = 2
            template = obj["spec"]["template"]
            template["metadata"].pop("annotations", None)
            manager, = template["spec"]["containers"]
            manager["image"] += "@" + CONTROLLERS[component]
            manager["args"] = [arg for arg in manager["args"]
                               if not arg.startswith(("--events-addr=", "--watch-all-namespaces"))]
            if component in {"kustomize-controller", "helm-controller"}:
                manager["args"].extend(["--requeue-dependency=2s", "--concurrent=6"])
            if component == "kustomize-controller":
                manager["args"].extend(["--no-remote-bases=true", "--no-cross-namespace-refs=true",
                                        "--feature-gates=ExternalArtifact=true,StrictPostBuildSubstitutions=true"])
            # Leave room for the first RabbitMQ operator rollout during adoption on 4 vCPUs.
            manager["resources"]["requests"]["cpu"] = "10m"
        yield obj


def resource(kind, name, spec):
    group = {"Kustomization": "kustomize.toolkit.fluxcd.io/v1", "HelmRelease": "helm.toolkit.fluxcd.io/v2"}
    return {
        "apiVersion": group[kind], "kind": kind, "metadata": {"namespace": namespace(name), "name": name},
        "spec": spec,
    }


def manifests(objects):
    # A generated Secret may carry placeholders, never values.
    documents = []
    for obj in objects:
        if not obj:
            continue
        if obj["kind"].endswith("List"):
            documents.append(manifests(obj["items"]))
        elif obj["kind"] == "Secret" and not (
            obj.keys() <= {"apiVersion", "kind", "metadata", "data", "stringData"}
            and obj["metadata"].keys() <= {"name", "namespace", "labels"}
            and obj.get("stringData", {}).keys() <= {"username", "uri", "port", "caSecretName"}
            and all(re.fullmatch(r"\${[A-Z][A-Z0-9_]*}", v) for v in obj.get("data", {}).values())
        ):
            raise ValueError("Secrets must contain only Flux variable references")
        else:
            documents.append(json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2).encode())
    return b"\n---\n".join(documents)


def read(*paths):
    for path in paths:
        docs = yaml.load_all((ROOT / path).read_bytes(), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
        yield from filter(None, docs)


def application_secrets():
    """Replace the entire set when a component changes or removes a credential template."""
    sync = "sync/application-secrets.yaml"
    paths = subprocess.check_output(["git", "-C", ROOT, "ls-files", "--", ":(glob)*/config/credentials.yaml"],
                                    text=True).splitlines()
    policy = yaml.safe_load((ROOT / "flux" / sync).read_bytes())
    return bundle(policy, manifests(read(*paths)))


def group(name, objects, *, depends=(), prune=True, wait=False, file="resources", **options):
    """The root Kustomization owns these child Kustomizations, including their dependency edges."""
    if name in WORLD_CLIENTS:
        depends = (*depends, "keycloak")
    spec = {
        "interval": "10m", "retryInterval": "10s", "timeout": f"{HEALTH_MINUTES.get(name, 8)}m", "prune": prune,
        "path": "./", "sourceRef": {"kind": "ExternalArtifact", "name": name}, **options,
    }
    if depends:
        spec["dependsOn"] = [{"name": dep, "namespace": namespace(dep)} for dep in depends]
    if wait:
        spec["wait"] = True
    if isinstance(objects, bytes) and name != "crds":
        raise ValueError("Only verified CRD bundles may skip manifest validation")
    data = objects if isinstance(objects, bytes) else manifests(objects)
    return bundle(resource("Kustomization", name, spec), data, file)


def bundle(policy, data, file="resources"):
    name = policy["metadata"]["name"]
    # Only a consumer of a changed address needs a new Flux generation.
    addresses = {k: v for k, v in ENDPOINTS.items() if ("${" + k + "}").encode() in data}
    if addresses:
        policy["spec"].setdefault("postBuild", {}).setdefault("substitute", {}).update(addresses)
    return {
        f"sync/{name}.yaml": manifests([policy]),
        f"{directory(name)}/{file}.yaml": data,
    }


def release(name, lab=None):
    """Use the same verified chart bytes, release name and Helm storage on first install and adoption."""
    archive = upstream.chart(name)
    namespace = upstream.CHARTS[name]
    values = inputs.gateway_values(lab) if name == "envoy-gateway" else inputs.values_file(name)
    strategy = {"name": "RetryOnFailure", "retryInterval": "30s"}
    action = {"crds": "Skip", "strategy": strategy, "disableTakeOwnership": True}
    spec = {
        "releaseName": name, "targetNamespace": namespace, "storageNamespace": namespace,
        "interval": "5m", "timeout": "4m", "maxHistory": 2,
        "chart": {"spec": {
            "chart": "./charts/" + archive.name,
            "sourceRef": {"kind": "GitRepository", "name": "workspace", "namespace": "gitops"},
            "reconcileStrategy": "ChartVersion",
        }},
        "install": action, "upgrade": action, "waitStrategy": {"name": "legacy"},
        "driftDetection": {"mode": "enabled"}, "values": values,
        "postRenderers": inputs.read(CONFIG / "post-renderers.yaml"),
    }
    if renderer := upstream.PINS[name].get("postRenderers"):
        spec["postRenderers"].extend(inputs.read(ROOT / renderer))
    if name == "otel-collector":
        spec["dependsOn"] = [{"name": "otel-target-allocator"}]
    elif name == "headlamp":
        values["hostAliases"] = lab["aliases"]
    elif name == "vault":
        server = values["server"]
        server["hostAliases"] = [a for a in lab["aliases"] if "sso.poc.localhost" in a["hostnames"]]
        server["standalone"]["config"] = (ROOT / "vault/config/server.hcl").read_text()
    controller = name in {"cert-manager", "external-secrets"}
    files = group("controllers" if controller else name, [resource("HelmRelease", name, spec)],
                  depends=("crds",) if controller else (), wait=controller or name == "knative-operator", file=name)
    overlay = ROOT / "flux/releases" / f"{name}.yaml"
    if overlay.is_file():
        folder = directory(name)
        files[f"{folder}/kustomization.yaml"] = overlay.read_bytes()
        for path in inputs.read(overlay)["resources"]:
            if f"{folder}/{path}" in files:
                continue
            source = ROOT / path
            if not source.is_relative_to(ROOT) or source.resolve() != source or "config" not in source.parts:
                raise ValueError(f"Invalid release manifest: {path}")
            files[f"{folder}/{path}"] = manifests(read(source))
    files["charts/" + archive.name] = archive.read_bytes()
    return files


def wait_releases(*names):
    reconcile_now("HelmRelease", names, 360)


def git(*args, data=None, env=None):
    return subprocess.check_output(["git", f"--git-dir={REPO}", *args], input=data, env=env).decode().strip()


def remove(names):
    paths = [path for name in names for path in (f"sync/{name}.yaml", directory(name) + "/")]
    if not paths:
        return {}
    return {path: None for path in git("ls-tree", "-r", "--name-only", "HEAD", "--", *paths).splitlines()}


def replicas(names, count):
    """Keep an explicit stop effective across the controllers' periodic drift checks."""
    files = {}
    groups = []
    tracked = set(git("ls-tree", "-r", "--name-only", "HEAD", "--", "resources").splitlines())
    for name in names:
        helm = name in upstream.APP_CHARTS
        path = f"{directory(name)}/{name if helm else 'resources'}.yaml"
        if path not in tracked:
            continue
        objects = list(yaml.safe_load_all(git("show", "HEAD:" + path)))
        if helm:
            release, = objects
            if count:
                release["spec"].pop("suspend", None)
            else:
                release["spec"]["suspend"] = True
        else:
            objects[-1]["spec"]["replicas"] = count
        groups.append(name)
        files[path] = manifests(objects)
    if not count and "mock-metrics" in names:
        files.update(remove(["metrics-api", *ORIGIN_BUDGETS]))
    if not count and "relay" in names:
        files.update(remove(["slack-notifications", "portal-notifications"]))
    elif not count and "backstage" in names:
        files.update(remove(["portal-notifications"]))
    if files:
        publish(files, wait_for=groups)
    return groups


def commit(files, *, reset=False):
    # An isolated index prevents accidental publication of .local, remotes or unrelated staged changes.
    head = None if reset else git("rev-parse", "HEAD")
    with tempfile.TemporaryDirectory(dir=STATE_DIR) as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=f"{tmp}/index")
        if head:
            git("read-tree", head, env=env)
        entries = []
        for path, data in files.items():
            if data is None:
                entries.append(f"0 {'0' * 40}\t{path}\n")
            else:
                oid = git("hash-object", "-w", "--stdin", data=data)
                entries.append(f"100644 {oid}\t{path}\n")
        git("update-index", "--index-info", data="".join(entries).encode(), env=env)
        tree = git("write-tree", env=env)
    if head and tree == git("rev-parse", "HEAD^{tree}"):
        return head, False
    revision = subprocess.check_output(["git", "-C", ROOT, "rev-parse", "HEAD"], text=True).strip()
    parents = ["-p", head] if head else []
    new = git("-c", "user.name=Local deployment", "-c", "user.email=flux@localhost",
              "commit-tree", tree, *parents, "-m", f"Workspace {revision}")
    git("update-ref", "refs/heads/cluster", new)
    return new, True


def request_source():
    subprocess.run([*KUBECTL, "-n", "gitops", "annotate", "--overwrite", "gitrepository/workspace",
                    f"{REQUEST}={time.time_ns()}"], check=True, stdout=subprocess.DEVNULL)


def targets(kind, names):
    # kubectl -f honors each manifest's namespace, including when waiting for deletion.
    return manifests(resource(kind, name, {}) for name in names)


def reconcile_now(kind, names, timeout):
    stamp = str(time.time_ns())
    refs = targets(kind, names)
    # The parent may reapply the object before the child controller handles this request.
    subprocess.run([*KUBECTL, "annotate", "--field-manager=flux-client-side-apply", "--overwrite",
                    "-f", "-", f"{REQUEST}={stamp}"],
                   input=refs, check=True, stdout=subprocess.DEVNULL)
    subprocess.run([*KUBECTL, "wait", "-f", "-", "--for=jsonpath={.status.lastHandledReconcileAt}=" + stamp,
                    "--for=condition=Ready", f"--timeout={timeout}s"], input=refs, check=True,
                   stdout=subprocess.DEVNULL)


def ready(obj):
    meta, status = obj.get("metadata", {}), obj.get("status", {})
    return status.get("observedGeneration") == meta.get("generation") and any(
        cond["type"] == "Ready" and cond["status"] == "True" for cond in status.get("conditions", [])
    )


def reconcile(revision, names):
    # The source-watcher records both the Git origin and the content revision of each directory.
    # Read both before treating an existing Ready condition as a successful rollout.
    origin = "cluster@sha1:" + revision
    minutes = max((HEALTH_MINUTES.get(name, 8) for name in names), default=8)
    deadline = time.monotonic() + (minutes + 2) * 60
    previous = None
    while time.monotonic() < deadline:
        state = json.loads(subprocess.check_output([*KUBECTL, "get", "kustomizations,externalartifacts", "-A", "-o", "json"]))
        index = {(obj["kind"], obj["metadata"]["name"]): obj for obj in state["items"]
                 if obj["metadata"]["namespace"] == namespace(obj["metadata"]["name"])}
        root = index.get(("Kustomization", "workspace"), {})
        if ready(root) and root["status"].get("lastAppliedRevision") == origin:
            pending = []
            for name in names:
                obj = index.get(("Kustomization", name), {})
                art = index.get(("ExternalArtifact", name), {}).get("status", {}).get("artifact", {})
                if art.get("metadata", {}).get("org.opencontainers.image.revision") != origin:
                    pending.append(name)
                elif (name.startswith("init-") or name == "keycloak") and any(
                    condition["type"] == "Healthy" and condition["reason"] == "HealthCheckFailed"
                    and condition.get("observedGeneration") == obj["metadata"]["generation"]
                    for condition in obj.get("status", {}).get("conditions", [])
                ):
                    job = obj["spec"]["postBuild"]["substitute"]["RUN_ID"]
                    prefix = "init-keycloak" if name == "keycloak" else name
                    raise SystemExit(f"{name} failed. Check kubectl -n {namespace(name)} logs job/{prefix}-{job}")
                elif not ready(obj) or obj["status"].get("lastAppliedRevision") != art["revision"]:
                    pending.append(name)
            if not pending:
                return
            if pending != previous:
                print(f"[flux] Waiting for {' '.join(pending)}", flush=True)
                previous = pending
        time.sleep(2)
    subprocess.run([*KUBECTL, "get", "gitrepositories,artifactgenerators,kustomizations,helmreleases", "-A"])
    raise SystemExit(f"Flux did not reconcile {origin}: {', '.join(names)}")


def publish(files, *, wait_for=None, resync=True):
    # Serialize ref updates so a later commit can't overtake a wait for an exact revision.
    names = [Path(path).stem for path in files if path.startswith("sync/") and files[path]]
    wanted = names if wait_for is None else list(wait_for)
    with (STATE_DIR / "flux.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        old = os.umask(0o022)  # The unprivileged Git Pod must be able to read new loose objects.
        try:
            revision, changed = commit(files)
        finally:
            os.umask(old)
        print(f"[flux] {revision[:10]} {' '.join(names)}", flush=True)
        if changed:
            request_source()
        reconcile(revision, wanted)
        if not changed and wanted and resync:
            reconcile_now("Kustomization", wanted, 600)


def wait(*names):
    reconcile(git("rev-parse", "HEAD"), names)


def bootstrap():
    ASSETS.mkdir(exist_ok=True, parents=True)
    node, = json.loads(subprocess.check_output([*KUBECTL, "get", "nodes", "-o", "json"]))["items"]
    cluster = subprocess.check_output([*KUBECTL, "get", "namespace/kube-system", "-o", "jsonpath={.metadata.uid}"])
    marker = STATE_DIR / "flux-cluster"
    reset = not (REPO / "HEAD").exists() or not marker.exists() or marker.read_bytes() != cluster
    # The first apply starts Flux. Its own Kustomization then manages the same distribution.
    files = group("flux-system", controllers(), prune=False, wait=True)
    files.update(group("namespaces", inputs.namespaces(), prune=False))
    if reset:
        old = os.umask(0o022)
        try:
            if not (REPO / "HEAD").exists():
                subprocess.run(["git", "init", "-q", "--bare", "--object-format=sha1", "--initial-branch=cluster", REPO],
                               check=True)
            commit(files, reset=True)
        finally:
            os.umask(old)
    install = [*KUBECTL, "apply", "--server-side", "--validate=strict", "--force-conflicts", "-f", "-"]
    print(f"[flux] Bootstrap Flux {upstream.PINS['flux']['version']} and local Git", flush=True)
    subprocess.run(install, input=files[directory("flux-system") + "/resources.yaml"], stdout=subprocess.DEVNULL, check=True)
    server = (CONFIG / "git.yaml").read_text().replace("$NODE_HOSTNAME", node["metadata"]["labels"]["kubernetes.io/hostname"])
    subprocess.run(install, input=server.encode(), check=True, stdout=subprocess.DEVNULL)
    subprocess.run([*KUBECTL, "-n", "flux-system", "rollout", "status", "deployment/git", *("deployment/" + c for c in CONTROLLERS),
                    "--timeout=180s"], check=True)
    subprocess.run(install, input=(CONFIG / "source.yaml").read_bytes(), check=True, stdout=subprocess.DEVNULL)
    # The controllers' artifact caches are ephemeral even when the node and
    # Ready conditions survive a restart. Refresh the source before its children.
    request_source()
    if reset:
        wait("flux-system", "namespaces")
    else:
        publish(files, resync=False)
    marker.write_bytes(cluster)


if __name__ == "__main__":
    bootstrap()
