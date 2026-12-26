"""Publish this checkout's public deployment inputs to the node's read-only Git server."""

import fcntl
import hashlib
import json
import math
import os
import re
import subprocess
import tempfile
import time
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from scripts.export_config import tracked
from . import manifests as inputs, upstream
from .images import BUILD_FOR
from .runtime import ASSETS, KUBECTL, ROOT, STATE_DIR

CONFIG = ROOT / "flux/config"
ENDPOINTS = yaml.safe_load((ROOT / "k8s/config/endpoints.yaml").read_bytes())
ENDPOINTS["OIDC_HOST"] = urlsplit(ENDPOINTS["OIDC_ISSUER"]).hostname
REPO = ASSETS / "infra.git"
CONTROLLERS = upstream.PINS["flux"]["controllers"]
REQUEST = "reconcile.fluxcd.io/requestedAt"
ORIGINS = ("origin-a", "origin-b")
# Do not time out a JVM that is still making progress. Include the initialization Jobs.
HEALTH_MINUTES = {name: math.ceil(obj["spec"].get("progressDeadlineSeconds", 480) / 60)
                  for name, obj in inputs.TEMPLATES.items()}
HEALTH_MINUTES.update({"init-grouper": 20, "keycloak": 30})
# Keep the same dependency for workloads, operators and standalone chart updates.
# The Gateway serves discovery and the Grouper worker prepares AD identities first.
WORLD_CLIENTS = {"aspire-dashboard", "backstage", "grouper-web", "headlamp",
                 "relay", "scim-server-ui-spring", "vault", "vaultwarden"}
SYNC = {obj["metadata"]["name"]: obj for obj in inputs.documents(*ROOT.glob("flux/sync/*.yaml"))}
NAMESPACES = {
    **inputs.NAMESPACES,
    "flux-system": "flux-system", "knative": "knative-operator", "init-grouper": "grouper",
    "trust": "cert-manager",
    "gateway": upstream.GATEWAY_NAMESPACE, "tool-routes": upstream.GATEWAY_NAMESPACE,
    **dict.fromkeys(("catalog", "slack-notifications", "portal-notifications", "runtime"), "portal"),
    **dict.fromkeys(("generators", "catalog-generators", "catalog-secrets"), "external-secrets"),
    **dict.fromkeys(("rabbitmq-topology", "rabbitmq-portal", "rabbitmq-slack", "rabbitmq-memberships", "event-display"), "rabbitmq"),
    **{name: obj["metadata"]["namespace"] for name, obj in SYNC.items()},
}


def namespace(name):
    return NAMESPACES.get(name, "toolbox" if name.startswith("init-") else "gitops")


def directory(name):
    return f"resources/{namespace(name)}/{name}"


def controllers():
    """Keep just the controllers used here from the pinned upstream distribution."""
    for obj in inputs.documents(upstream.fetch("flux")):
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
            obj.keys() <= {"apiVersion", "kind", "metadata", "data", "stringData", "immutable"}
            and isinstance(obj.get("immutable", False), bool)
            and obj["metadata"].keys() <= {"name", "namespace", "labels"}
            and obj.get("stringData", {}).keys() <= {"username", "uri", "port", "caSecretName"}
            and all(re.fullmatch(r"\${[A-Z][A-Z0-9_]*}", v) for v in obj.get("data", {}).values())
        ):
            raise ValueError("Secrets must contain only Flux variable references")
        else:
            documents.append(json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2).encode())
    return b"\n---\n".join(documents)


def application_secrets():
    """Replace the entire set when a component changes or removes a credential template."""
    return bundle("application-secrets", inputs.documents(*tracked(":(glob)*/config/credentials.yaml")))


def group(name, objects, *, depends=(), prune=True, wait=False, file="resources", lab=None, **options):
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
    return bundle(name, objects, file=file, spec=spec, lab=lab)


def bundle(name, objects=None, *, file="resources", spec=None, lab=None):
    policy = deepcopy(SYNC[name]) if spec is None else resource("Kustomization", name, spec)
    folder = directory(name)
    files = {}
    if isinstance(objects, bytes) and name != "crds":
        raise ValueError("Only verified CRD bundles may skip manifest validation")
    if objects is not None:
        files[f"{folder}/{file}.yaml"] = objects if isinstance(objects, bytes) else manifests(objects)
    overlay = ROOT / "flux/resources" / f"{name}.yaml"
    if overlay.is_file():
        files[f"{folder}/kustomization.yaml"] = overlay.read_bytes()
        declaration, = inputs.documents(overlay)
        for path in declaration["resources"]:
            if f"{folder}/{path}" in files:
                continue
            source = ROOT / path
            if not re.fullmatch(r"[a-z0-9-]+/config/[a-z0-9./_-]+\.ya?ml", path) or source.resolve() != source:
                raise ValueError(f"Invalid public manifest: {path}")
            files[f"{folder}/{path}"] = manifests(inputs.documents(source))
    # Only publish variables this component consumes. Keep unrelated generations stable.
    refs = {k: v for k, v in substitutions(lab).items()
            if any(("${" + k + "}").encode() in data for data in files.values())}
    if refs:
        policy["spec"].setdefault("postBuild", {}).setdefault("substitute", {}).update(refs)
    files[f"sync/{name}.yaml"] = manifests([policy])
    return files


def substitutions(lab):
    variables = ENDPOINTS.copy()
    if lab:
        variables.update({service.upper() + "_IP": entry["ip"] for service, entry in lab.get("aliases", {}).items()})
        for app, image in lab.get("images", {}).items():
            if key := BUILD_FOR.get(app):
                prefix = key.upper().replace("-", "_")
                variables[prefix + "_IMAGE"] = image
                variables[prefix + "_IMAGE_ID"] = lab.get("revisions", {}).get(image, image.split("@")[-1])
                variables[prefix + "_PULL_POLICY"] = "Never" if image.startswith("localhost/") else "IfNotPresent"
    return variables


def release(name, lab=None):
    """Use the same verified chart bytes, release name and Helm storage on first install and adoption."""
    archive = upstream.fetch(name)
    pin = upstream.PINS[name]
    spec, values = inputs.documents(CONFIG / "helm-release.yaml", pin.get("values", f"{name}/config/values.yaml"))
    spec["chart"]["spec"]["chart"] = "./charts/" + archive.name
    spec["values"] = values
    if renderer := pin.get("postRenderers"):
        extra, = inputs.documents(renderer)
        spec["postRenderers"].extend(extra)
    objects = []
    if name == "envoy-gateway":
        if lab is None:
            del values["config"]["envoyGateway"]["extensionManager"]
        elif "rls" in lab["images"]:
            limits = (inputs.GATEWAY / "controller/values-limits.yml").read_text()
            config = inputs.resource("ConfigMap", "envoy-gateway-limits", namespace=pin["namespace"],
                                     data={"values.yaml": limits})
            config["metadata"]["labels"] = {"reconcile.fluxcd.io/watch": "Enabled"}
            objects.append(config)
            spec["valuesFrom"] = [{"kind": "ConfigMap", "name": "envoy-gateway-limits"}]
        # The chart doesn't restart the controller when only its mounted ConfigMap changes.
        # Two registries may serve the same digest with different image references.
        settings = [values, objects, lab["images"]["rls"] if objects else None]
        digest = hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()
        values["deployment"]["pod"]["annotations"]["poc.localhost/controller-config"] = (
            digest + "-${RLS_IMAGE_ID}" if objects else digest)
    elif name == "otel-collector":
        spec["dependsOn"] = [{"name": "otel-target-allocator"}]
    elif name == "vault":
        values["server"]["standalone"]["config"] = (ROOT / "vault/config/server.hcl").read_text()
    controller = name in {"cert-manager", "external-secrets"}
    objects.append(resource("HelmRelease", name, spec))
    files = group("controllers" if controller else name, objects, lab=lab, file=name,
                  depends=("crds",) if controller else (), wait=controller or name == "knative-operator")
    files["charts/" + archive.name] = archive.read_bytes()
    return files


def git(*args, data=None, env=None):
    return subprocess.check_output(["git", f"--git-dir={REPO}", *args], input=data, env=env).decode().strip()


def remove(names):
    paths = [path for name in names for path in (f"sync/{name}.yaml", directory(name) + "/")]
    if not paths:
        return {}
    return {path: None for path in git("ls-tree", "-r", "--name-only", "HEAD", "--", *paths).splitlines()}


def scale(names, *, stop):
    """Keep an explicit stop effective across the controllers' periodic drift checks."""
    files = {}
    groups = []
    shutdown, = inputs.documents(CONFIG / "stop.yaml")
    tracked = set(git("ls-tree", "--name-only", "HEAD:sync").splitlines())
    for name in names:
        if f"{name}.yaml" not in tracked:
            continue
        path = f"sync/{name}.yaml"
        policy = json.loads(git("show", "HEAD:" + path))
        spec = policy["spec"]
        patches = [p for p in spec.pop("patches", []) if p not in shutdown]
        if stop:
            patches.extend(shutdown)
        if patches:
            spec["patches"] = patches
        groups.append(name)
        files[path] = manifests([policy])
    if stop and "mock-metrics" in names:
        files.update(remove(["metrics-api", *ORIGINS]))
    if stop and "relay" in names:
        files.update(remove(["slack-notifications", "portal-notifications"]))
    elif stop and "backstage" in names:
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


def reconcile_now(kind, names, timeout=None):
    stamp = str(time.time_ns())
    refs = targets(kind, names)
    # The parent may reapply the object before the child controller handles this request.
    subprocess.run([*KUBECTL, "annotate", "--field-manager=flux-client-side-apply", "--overwrite",
                    "-f", "-", f"{REQUEST}={stamp}"],
                   input=refs, check=True, stdout=subprocess.DEVNULL)
    if timeout is None:
        return stamp
    subprocess.run([*KUBECTL, "wait", "-f", "-", "--for=jsonpath={.status.lastHandledReconcileAt}=" + stamp,
                    "--for=condition=Ready", f"--timeout={timeout}s"], input=refs, check=True,
                   stdout=subprocess.DEVNULL)


def ready(obj):
    meta, status = obj.get("metadata", {}), obj.get("status", {})
    return status.get("observedGeneration") == meta.get("generation") and any(
        cond["type"] == "Ready" and cond["status"] == "True" for cond in status.get("conditions", [])
    )


def reconcile(names, revision=None, *, refresh=()):
    # The source-watcher records both the Git origin and the content revision of each directory.
    # Read both before treating an existing Ready condition as a successful rollout.
    revision = revision or git("rev-parse", "HEAD")
    origin = "cluster@sha1:" + revision
    minutes = max((HEALTH_MINUTES.get(name, 8) for name in names), default=8)
    deadline = time.monotonic() + (minutes + 2) * 60
    previous = stamp = None
    while time.monotonic() < deadline:
        state = json.loads(subprocess.check_output([*KUBECTL, "get", "kustomizations,externalartifacts", "-A", "-o", "json"]))
        index = {(obj["kind"], obj["metadata"]["name"]): obj for obj in state["items"]
                 if obj["metadata"]["namespace"] == namespace(obj["metadata"]["name"])}
        root = index.get(("Kustomization", "workspace"), {})
        if ready(root) and root["status"].get("lastAppliedRevision") == origin:
            if refresh and stamp is None:
                stamp = reconcile_now("Kustomization", sorted(refresh))
            pending = []
            for name in names:
                obj = index.get(("Kustomization", name), {})
                art = index.get(("ExternalArtifact", name), {}).get("status", {}).get("artifact", {})
                if art.get("metadata", {}).get("org.opencontainers.image.revision") != origin:
                    pending.append(name)
                elif name in refresh and obj.get("status", {}).get("lastHandledReconcileAt") != stamp:
                    pending.append(name)
                elif (name.startswith("init-") or name == "keycloak") and (
                    obj.get("status", {}).get("lastAttemptedRevision") == art["revision"] and any(
                        condition["type"] == "Healthy" and condition["reason"] == "HealthCheckFailed"
                        and condition.get("observedGeneration") == obj["metadata"]["generation"]
                        for condition in obj["status"].get("conditions", [])
                    )
                ):
                    docs = yaml.safe_load_all(git("show", f"{revision}:{directory(name)}/resources.yaml"))
                    job = next(doc["metadata"]["name"] for doc in docs if doc["kind"] == "Job")
                    raise SystemExit(f"{name} failed. Check kubectl -n {namespace(name)} logs job/{job}")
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


def publish(files, *, wait_for=None, resync=None):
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
        # Flux watches each artifact and policy separately. A change to one sibling
        # does not trigger drift correction for the others selected by this command.
        refresh = set(names if resync is None else resync)
        if changed:
            request_source()
            if refresh:
                paths = git("diff", "--no-renames", "--name-only", revision + "^", revision, "--", "sync", "resources")
                for path in paths.splitlines():
                    refresh.discard(Path(path).stem if path.startswith("sync/") else path.split("/")[2])
        reconcile(wanted, revision, refresh=refresh)
    return names


def bootstrap():
    ASSETS.mkdir(exist_ok=True, parents=True)
    node, = json.loads(subprocess.check_output([*KUBECTL, "get", "nodes", "-o", "json"]))["items"]
    cluster = subprocess.check_output([*KUBECTL, "get", "namespace/kube-system", "-o", "jsonpath={.metadata.uid}"])
    marker = STATE_DIR / "flux-cluster"
    reset = not (REPO / "HEAD").exists() or not marker.exists() or marker.read_bytes() != cluster
    # The first apply starts Flux. Its own Kustomization then manages the same distribution.
    files = group("flux-system", controllers(), prune=False, wait=True)
    files.update(group("namespaces", inputs.documents(*sorted(ROOT.glob("*/config/000-namespace.yaml"))), prune=False))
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
        reconcile(["flux-system", "namespaces"])
    else:
        publish(files, resync=())
    marker.write_bytes(cluster)


if __name__ == "__main__":
    bootstrap()
