#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
engine=${CONTAINER_ENGINE:-docker}
for service in $("$engine" compose config --services); do
  id=$("$engine" compose ps -q "$service")
  "$engine" inspect "$id" | python3 -c '
import json, sys
container, = json.load(sys.stdin)
assert container["State"]["Running"], container["Name"]
service = container["Config"]["Labels"]["com.docker.compose.service"]
assert container["HostConfig"]["ReadonlyRootfs"], container["Name"]
tmpfs = set(container["HostConfig"].get("Tmpfs") or {})
tmpfs.update(m["Destination"] for m in container["Mounts"] if m["Type"] == "tmpfs")
if service not in {"extension", "headlamp", "mock-metrics"}:
  assert {"/tmp", "/run"} <= tmpfs, (container["Name"], tmpfs)
if service == "toolbox":
  assert "/var/lib/sss" in tmpfs, tmpfs
mounted = {m["Destination"] for m in container["Mounts"] if m["Type"] == "bind" and not m["RW"]}
expected = {
  "toolbox": {"/poc/bootstrap", "/opt/poc/ad", "/opt/poc/grouper", "/opt/poc/keycloak",
              "/run/configmaps/kcp", "/run/configmaps/resource", "/run/configmaps/errors.lua", "/run/configmaps/portal",
              "/run/configmaps/crds", "/run/configmaps/gateway/errors", "/run/configmaps/gateway/identity",
              "/run/configmaps/gateway/limits", "/run/configmaps/gateway/routes"},
  "keycloak": {"/run/configmaps/keycloak"},
  "grouper-web": {"/run/grouper/scripts", "/run/configmaps/grouper"},
  "grouper-worker": {"/run/grouper/scripts", "/run/configmaps/grouper"},
  "mock-idp": {"/config"},
  "postgres": {"/opt/poc"},
  "backstage": {"/app/app-config.backend.yaml", "/app/app-config.integrations.yaml",
                "/app/examples/api/catalog.yaml"},
}.get(service, set())
assert expected <= mounted, (service, expected - mounted)
if service == "relay":
  volumes = [m for m in container["Mounts"] if m["Type"] == "volume"]
  assert [(m["Destination"], m["RW"]) for m in volumes] == [("/run/notifications", False)]
if service in {"keycloak", "backstage", "grouper-web", "grouper-worker", "scim-ui"}:
  volumes = {m["Destination"] for m in container["Mounts"] if m["Type"] == "volume" and not m["RW"]}
  assert "/run/configmaps/trust" in volumes, service
  if service == "keycloak":
    assert {"/run/secrets/keytabs", "/run/secrets/vault"} <= volumes, volumes
print(container["Name"], "filesystem checks passed")
'
done
"$engine" compose exec -T toolbox sh -es <<'TOOLBOX'
test "$(command -v poc-init)" = /poc/bootstrap/bin/poc-init
test "$(command -v poc-runtime)" = /poc/bootstrap/bin/poc-runtime
test -s "$KUBECONFIG"
test -s /var/lib/poc/toolbox/ssh_host_ed25519_key
test "$(stat -c %U /var/lib/sss/db)" = sssd
psql --version | grep -F 'PostgreSQL) 17.'
rpm -qf "$(command -v kubectl)" --queryformat '%{NAME}\n' | grep -Fx kubectl
kubectl version --client
if command -v postgres || command -v envoy-gateway; then exit 1; fi
TOOLBOX
"$engine" compose exec -T postgres sh -es <<'POSTGRES'
for file in init-db.sql scim/init.sql scim/check.sql employment.sql workflow-notifications.sql licenses.sql seat-requests.sql backstage.sql; do
  test -s "/opt/poc/$file" || { echo "Missing SQL file: /opt/poc/$file" >&2; exit 1; }
done
POSTGRES
"$engine" compose exec -T keycloak sh -es <<'KEYCLOAK'
test "$(id -u)" -ne 0
test -r /run/secrets/keytabs/keycloak.keytab
test -r "$KC_VAULT_DIR/world_keycloak-ldap"
test -r /run/configmaps/keycloak/krb5.conf
file=$(mktemp /opt/keycloak/data/.write-test.XXXXXX)
rm "$file"
KEYCLOAK
"$engine" compose exec -T grouper-worker sh -es <<'WORKER'
test -r /run/grouper/scripts/ad-consistency-guid.gsh
test -r /run/grouper/scripts/organization.gsh
test "$(curl -s -o /dev/null -w '%{http_code}' http://localhost:8080/grouper/servicesRest/v7_10_001/subjects)" = 404
WORKER
"$engine" compose exec -T grouper-web sh -es <<'GROUPER'
rpm -q java-21-openjdk-headless
test "$(readlink -f "$(command -v java)")" = "$JAVA_HOME/bin/java"
set -- "$GROUPER_HOME"/lib/byte-buddy-[0-9]*.jar
test "$#" -eq 1
test "$1" = "$GROUPER_HOME/lib/byte-buddy-1.18.17.jar"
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
