"""Render the single-node lab from the existing Compose project (Python 3 + PyYAML)."""
import json
from pathlib import Path
import subprocess
import yaml

SYS = "envoy-gateway-system"
POC = "poc"
services = json.loads(subprocess.check_output([
    "docker", "compose", "-f", "compose.yaml", "--profile", "test", "config", "--format", "json"
]))["services"]
out = Path("local/kind")
out.mkdir(parents=True, exist_ok=True)


def save(name, resources):
    (out / name).write_text(json.dumps(dict(apiVersion="v1", kind="List", items=resources)))


def obj(kind, name, ns, **attrs):
    return dict(apiVersion="v1", kind=kind, metadata=dict(name=name, namespace=ns), **attrs)


def config(name, ns, **files):
    return obj("ConfigMap", name, ns, data={k: Path(v).read_text() for k, v in files.items()})


def container(name, **opts):
    svc = services[name]
    env = {k: str(v) for k, v in svc.get("environment", {}).items() if k != "KUBECONFIG"}
    return dict(name=name, image=f"docker.io/lab/{name}:v1", imagePullPolicy="Never",
                env=[dict(name=k, value=v) for k, v in env.items()], **opts)


def pod(name, ns, containers, volumes=(), **opts):
    return obj("Pod", name, ns, spec=dict(containers=containers, enableServiceLinks=False,
               automountServiceAccountToken=False, volumes=list(volumes), **opts))


def service(name, ns, *ports):
    return obj("Service", name, ns, spec=dict(selector={"app": name}, ports=[
        dict(name=f"tcp-{p}", port=p) for p in ports]))


def cm(name):
    return dict(name=name, configMap=dict(name=name))


def key(name, source):
    return dict(name=name, secret=dict(secretName=source, defaultMode=0o440))


def mount(name, path, sub=None):
    m = dict(name=name, mountPath=path, readOnly=True)
    if sub:
        m["subPath"] = sub
    return m


rbac = list(yaml.safe_load_all(Path("config/kcp/access.yaml").read_text()))
role = "kind-certgen"
api = "rbac.authorization.k8s.io"
for kind, data in [
    ("Role", dict(rules=[dict(apiGroups=[""], resources=["secrets"],
                              verbs=["get", "create", "update", "patch"])])),
    ("RoleBinding", dict(roleRef=dict(apiGroup=api, kind="Role", name=role),
                         subjects=[dict(kind="ServiceAccount", name=role, namespace=SYS)])),
]:
    entry = obj(kind, role, SYS, **data)
    entry["apiVersion"] = api + "/v1"
    rbac.append(entry)
rbac.append(obj("ServiceAccount", role, SYS))
save("access.json", rbac)
tool = container("toolbox", command=["sleep", "infinity"],
                 volumeMounts=[mount("bootstrap", "/poc/bootstrap")])
prep = pod("toolbox", SYS, [tool], [cm("bootstrap")], serviceAccountName=role)
prep["spec"]["automountServiceAccountToken"] = True
save("prepare.json", [config("bootstrap", SYS, **{"__main__.py": "bootstrap/__main__.py",
                      "identity.py": "kind/identity.py"}), prep])

resources = []
for path in sorted(Path("config/resource").glob("*.y*ml")):
    for item in yaml.safe_load_all(path.read_text()):
        if not item:
            continue
        if item["kind"] == "Service" and item["metadata"]["name"] == "httpbun":
            item["spec"]["selector"] = {"app": "httpbun"}
            # Keep the FQDN expected by tests/base_routes.py. Kubernetes-managed
            # EndpointSlices supply pod IPs to DNS, not to Envoy directly.
            backend = obj("Backend", "httpbun", POC, spec=dict(endpoints=[
                dict(fqdn=dict(hostname="httpbun.poc.svc.cluster.local", port=80))]))
            backend["apiVersion"] = "gateway.envoyproxy.io/v1alpha1"
            resources.append(backend)
        if item["kind"] == "HTTPRoute" and item["metadata"]["name"] == "httpbun":
            item["spec"]["rules"][0]["backendRefs"] = [
                dict(group="gateway.envoyproxy.io", kind="Backend", name="httpbun")]
        if item["kind"] == "EndpointSlice" and item["metadata"]["name"] == "httpbun":
            continue  # Kubernetes maintains this slice from the selector.
        resources.append(item)
save("routes.json", resources)

gateway = container("gateway", securityContext=dict(capabilities=dict(add=["NET_BIND_SERVICE"])),
                    volumeMounts=[mount("config", "/run/configmaps/config.yaml", "config.yaml"),
                                  mount("egcert", "/resources/certs/envoy-gateway"),
                                  mount("envoy", "/resources/certs/envoy")],
                    readinessProbe=dict(httpGet=dict(path="/ready", port=19001),
                                        periodSeconds=1, timeoutSeconds=1, failureThreshold=60))
tests = container("tests", command=["sleep", "infinity"], volumeMounts=[mount("client", "/run/secrets")])
gateway["volumeMounts"].append(dict(name="runtime", mountPath="/run/eg"))
gw = pod("gateway", SYS, [gateway, tests], [dict(name="runtime", emptyDir={}),
         cm("config"), key("egcert", "envoy-gateway"),
         key("envoy", "envoy"), key("client", "client")], serviceAccountName="gateway",
         securityContext=dict(fsGroup=10001),
         hostAliases=[dict(ip="127.0.0.1", hostnames=[x+".poc.localhost" for x in ("app","httpbun","idp","load")])])
# Give only the Gateway container the API credentials.
gw["spec"]["volumes"].append(dict(name="api", projected=dict(sources=[
    dict(serviceAccountToken=dict(path="token", expirationSeconds=3600)),
    dict(configMap=dict(name="kube-root-ca.crt", items=[dict(key="ca.crt", path="ca.crt")])),
    dict(downwardAPI=dict(items=[dict(path="namespace", fieldRef=dict(fieldPath="metadata.namespace"))]))
])))
gateway["volumeMounts"].append(mount("api", "/var/run/secrets/kubernetes.io/serviceaccount"))
rls = pod("rls", SYS, [container("rls", volumeMounts=[mount("tls", "/run/secrets/rls")])],
          [key("tls", "envoy-rate-limit")], securityContext=dict(fsGroup=10001))
idp = pod("mock-idp", POC, [container("mock-idp", volumeMounts=[
    mount("idp", "/run/secrets"), mount("mock", "/run/configmaps")])],
    [key("idp", "idp"), cm("mock")], securityContext=dict(fsGroup=10001))
valkey = pod("valkey", POC, [container("valkey", args=services["valkey"]["command"],
             volumeMounts=[mount("redis", "/run/configmaps")])], [cm("redis")])
http = pod("httpbun", POC, [container("httpbun")])
for item in (gw, rls, valkey, http, idp):
    item["metadata"]["labels"] = {"app": item["metadata"]["name"]}
aliases = [obj("Service", n, POC, spec=dict(type="ExternalName",
           externalName=f"{n}.{SYS}.svc.cluster.local")) for n in ("gateway", "rls")]
save("apps.json", [
    config("config", SYS, **{"config.yaml":"gateway/config.yaml"}),
    config("mock", POC, **{"config.json":"mockidp/config.json"}),
    config("redis", POC, **{"valkey.conf":"valkey/valkey.conf"}),
    service("mock-idp", POC, 8080), service("valkey", POC, 6379),
    service("gateway", SYS, 80, 443, 18001), service("rls", SYS, 6070, 8081),
    *aliases, http, valkey, idp, gw, rls])
