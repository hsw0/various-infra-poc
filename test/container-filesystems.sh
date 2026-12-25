#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
engine=${CONTAINER_ENGINE:-$PWD/scripts/k8s/engine.py}
"$engine" kubectl get pods -A -o json | python3 -c '
import json, sys
from scripts.k8s.manifests import GROUPS, by_namespace, check_host_path, claims, workload_name
expected = {
  "envoy-gateway": {"/config", "/certs", "/eg-extension"},
  "envoy": {"/certs"},
  "rls": {"/run/secrets/rls", "/run/secrets/valkey"},
  "mock-metrics": {"/run/secrets/mock-metrics", "/var/run/secrets/kubernetes.io/serviceaccount", "/metrics"},
  "headlamp": {"/run/secrets/kubernetes.io/serviceaccount", "/run/configmaps/trust", "/headlamp/plugins"},
  "tests": {"/run/configmaps/trust", "/run/secrets/tests", "/run/secrets/keycloak"},
  "aspire-dashboard": {"/run/configmaps/trust"},
  "ad": {"/run/configmaps/trust", "/run/secrets/ldaps"},
  "toolbox": {"/poc/bootstrap", "/opt/poc/ad", "/opt/poc/grouper", "/opt/poc/keycloak",
              *("/run/configmaps/postgres/" + service for service in ("backstage", "grouper", "keycloak", "scim", "vaultwarden")),
              "/run/configmaps/portal",
              "/run/configmaps/kubeconfig.yaml", "/run/configmaps/trust"},
  "keycloak": {"/run/configmaps/keycloak", "/run/configmaps/clients", "/run/configmaps/catalog", "/run/secrets/kubernetes.io/serviceaccount"},
  "grouper-web": {"/run/grouper/scripts", "/run/configmaps/grouper", "/run/configmaps/catalog", "/run/secrets"},
  "grouper-worker": {"/run/grouper/scripts", "/run/configmaps/grouper", "/run/configmaps/catalog", "/run/secrets"},
  "mock-idp": {"/run/configmaps/mock-idp"},
  "postgres": {"/docker-entrypoint-initdb.d"},
  "relay": {"/run/configmaps/notifications", "/run/configmaps/trust", "/run/secrets/keycloak"},
  "vaultwarden": {"/run/configmaps/vaultwarden", "/run/configmaps/trust"},
  "vault": {"/openbao/plugins", "/openbao/tls", "/openbao/ca", "/openbao/seal", "/openbao/oidc"},
  "mailpit": {"/run/secrets/smtp", "/run/secrets/tls"},
  "backstage": {"/run/configmaps/backstage", "/run/configmaps/catalog", "/run/secrets"},
}
namespaces = by_namespace(GROUPS["all"])
observed = set()
mounted_claims = set()
shared = set()
for pod in json.load(sys.stdin)["items"]:
  if pod["metadata"]["namespace"] not in namespaces or pod["metadata"].get("deletionTimestamp"):
    continue
  if any(ref["kind"] == "Job" for ref in pod["metadata"].get("ownerReferences", [])):
    continue
  assert pod["status"]["phase"] == "Running", pod["metadata"]["name"]
  volumes = {v["name"]: v for v in pod["spec"]["volumes"]}
  for volume in volumes.values():
    if "hostPath" in volume:
      path = volume["hostPath"]["path"]
      check_host_path(path)
      shared.add(path)
    if "persistentVolumeClaim" in volume:
      mounted_claims.add((pod["metadata"]["namespace"], volume["persistentVolumeClaim"]["claimName"]))
  for container in pod["spec"]["containers"]:
    service = workload_name(container["name"])
    observed.add(service)
    security = container["securityContext"]
    assert security["readOnlyRootFilesystem"], service
    if service in {"envoy", "shutdown-manager"}:
      assert security["runAsNonRoot"] and not security["allowPrivilegeEscalation"], service
      assert security["capabilities"] == {"drop": ["ALL"]}, service
      assert "app" not in pod["metadata"]["labels"]
      sysctls = {item["name"]: item["value"] for item in pod["spec"]["securityContext"]["sysctls"]}
      assert sysctls["net.ipv4.ip_unprivileged_port_start"] == "1"
    mounts = {m["mountPath"]: m for m in container["volumeMounts"]}
    tmpfs = {p for p, m in mounts.items() if volumes[m["name"]].get("emptyDir", {}).get("medium") == "Memory"}
    if service == "envoy-gateway":
      assert {"/tmp", "/var/lib/eg/wasm"} <= tmpfs, tmpfs
    elif service == "shutdown-manager":
      assert "emptyDir" in volumes[mounts["/tmp"]["name"]]
    elif service in {"vault", "vaultwarden"}:
      assert "/tmp" in tmpfs, (service, tmpfs)
    elif service not in {"custom-extension", "headlamp", "mock-metrics", "envoy", "otel-collector", "otel-target-allocator"}:
      assert {"/tmp", "/run"} <= tmpfs, (service, tmpfs)
    if service == "toolbox":
      assert "/var/lib/sss" in tmpfs, tmpfs
      assert not any("hostPath" in v for v in volumes.values())
    if service == "valkey":
      secrets = {v["name"] for v in volumes.values() if v.get("secret", {}).get("secretName") == "valkey-users"}
      assert len(secrets) == 1 and not any(m["name"] in secrets for m in mounts.values())
      assert any(m["name"] in secrets and m["readOnly"] for c in pod["spec"]["initContainers"] for m in c["volumeMounts"])
    readonly = {p for p, m in mounts.items() if m.get("readOnly")}
    assert expected.get(service, set()) <= readonly, (service, readonly)
    if service == "relay":
      assert readonly == expected[service], readonly
    if service in {"keycloak", "backstage", "grouper-web", "grouper-worker", "scim-server-ui-spring"}:
      assert "/run/configmaps/trust" in readonly, service
    if service == "keycloak":
      assert {"/run/secrets/keytabs", "/run/secrets/vault"} <= readonly, readonly
    print(service, "filesystem checks passed")
expected_claims = {(o["metadata"]["namespace"], o["metadata"]["name"]) for o in claims("all")}
expected_claims.add(("vault", "data-vault-0"))
assert mounted_claims == expected_claims, mounted_claims ^ expected_claims
assert len(shared) == 2, shared
print("Direct node paths:", *sorted(shared))
required = set(GROUPS["all"]) | {"otel-target-allocator", "envoy", "shutdown-manager"}
assert not required - observed, required - observed
'
"$engine" exec toolbox sh -es <<'TOOLBOX'
test "$(hostname -f)" = toolbox.directory.poc.test
for root in /home /var/lib/poc; do
  writable=$(find "$root" -maxdepth 0 -perm /022 -print)
  test -z "$writable"
done
test "$(command -v poc-init)" = /poc/bootstrap/bin/poc-init
test "$(command -v poc-runtime)" = /poc/bootstrap/bin/poc-runtime
test -s "$KUBECONFIG"
test -s /var/lib/poc/toolbox/ssh_host_ed25519_key
test "$(stat -c %U /var/lib/sss/db)" = sssd
psql --version | grep -F 'PostgreSQL) 17.'
rpm -qf "$(command -v kubectl)" --queryformat '%{NAME}\n' | grep -Fx kubectl
kubectl version --client
if command -v postgres || command -v envoy-gateway; then exit 1; fi
test ! -e /run/configmaps/postgres/scim/schema/LICENSE
for file in grouper/init.sql keycloak/init.sql scim/check.sql scim/init.sql backstage/init.sql vaultwarden/init.sql grouper/employment.sql \
    grouper/workflow-notifications.sql grouper/licenses.sql grouper/seat-requests.sql; do
  test -s "/run/configmaps/postgres/$file" || { echo "Missing SQL file: $file" >&2; exit 1; }
done
test "$(poc-runtime psql -qAt -c 'SELECT current_user, rolsuper, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname = current_user')" = 'svc_toolbox|f|t|t'
TOOLBOX
"$engine" exec postgres sh -es <<'POSTGRES'
test "$(ls /docker-entrypoint-initdb.d)" = init-toolbox.sql
test ! -e /opt/poc/init-db.sql
if env | cut -d= -f1 | grep -Eq '^(BACKSTAGE_DB|GROUPER_DATABASE_PASSWORD|LICENSE_DATABASE_PASSWORD|KC_DB_PASSWORD|SCIM(_UI)?_DB_PASSWORD)$'; then
  echo "Application passwords reached PostgreSQL" >&2
  exit 1
fi
POSTGRES
"$engine" exec keycloak sh -es <<'KEYCLOAK'
test "$(id -u)" -ne 0
test -r /run/secrets/keytabs/keycloak.keytab
test -r "$KC_VAULT_DIR/world_keycloak-ldap"
test -r /run/configmaps/keycloak/krb5.conf
file=$(mktemp /opt/keycloak/data/.write-test.XXXXXX)
rm "$file"
KEYCLOAK
"$engine" exec grouper-worker sh -es <<'WORKER'
test -r /run/grouper/scripts/ad-consistency-guid.gsh
test ! -e /run/grouper/scripts/notifications.gsh
test ! -e /run/secrets/keycloak/token
test -r /run/grouper/scripts/organization.gsh
test "$(curl -s -o /dev/null -w '%{http_code}' http://localhost:8080/grouper/servicesRest/v7_10_001/subjects)" = 404
WORKER
"$engine" exec grouper-web sh -es <<'GROUPER'
rpm -q java-21-openjdk-headless
test "$(readlink -f "$(command -v java)")" = "$JAVA_HOME/bin/java"
set -- "$GROUPER_HOME"/lib/byte-buddy-[0-9]*.jar
test "$#" -eq 1
test "$1" = "$GROUPER_HOME/lib/byte-buddy-1.18.17.jar"
test ! -e /run/secrets/keycloak/token
test -r /run/grouper/scripts/portal-workflow.gsh
test -r /run/grouper/scripts/portal-licenses.gsh
test "$(id -u)" -ne 0
test "$(stat -c %a /tmp/grouper-runtime)" = 700
test -r /tmp/grouper-runtime/cacerts
test -w /tmp/grouper-runtime/ddlScripts
for dir in /opt/tomcat/work /opt/tomcat/temp /opt/tomcat/logs /opt/grouper/instrumentation; do
  file=$(mktemp "$dir/.write-test.XXXXXX")
  rm "$file"
done
GROUPER
