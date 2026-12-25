#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

fixture=$(mktemp -d)
trap 'rm -rf "$fixture"' EXIT
mkdir "$fixture/full" "$fixture/roundtrip"
bash scripts/export-config.sh "$fixture/full"
test -x "$fixture/full/bootstrap/bin/poc-init"
test -x "$fixture/full/bootstrap/bin/poc-runtime"

# Validate all public ConfigMap projections before starting a node.
python3 - "$fixture/full" <<'PY'
import sys
from pathlib import Path
from scripts.k8s import manifests

config = Path(sys.argv[1]).resolve()
# Toolbox applies every exported gateway policy recursively. Never send it controller
# values, CRDs, RBAC or certificates. Catch a missing allowlist entry for a new route.
gateway = Path("gateway/config")
policies = {p for p in gateway.glob("*/*.yml") if p.parent.name not in {"controller", "crds", "infrastructure"}}
policies.remove(gateway / "observability/headlamp.yml")  # Released with the Headlamp Service by Helm.
exported = {p.relative_to(config) for p in (config / gateway).rglob("*") if p.is_file()}
assert policies == exported, policies ^ exported
assert not (config / "portal/config/crds").exists()
assert not (config / "k8s").exists()
assert {p.name for p in (config / "postgres/mounts").iterdir()} == {"init-toolbox.sql"}
for app in ("backstage", "grouper", "keycloak", "scimsandbox", "vaultwarden"):
    sql = config / app / "mounts/postgres"
    assert (sql / "init.sql").is_file()
    assert all(p.suffix == ".sql" for p in sql.rglob("*") if p.is_file())
settings = config / "backstage/mounts"
assert {str(p.relative_to(settings)) for p in settings.rglob("*") if p.is_file()} == {
    "app-config.backend.yaml", "app-config.integrations.yaml", "examples/catalog.yaml", "postgres/init.sql"
}
checked = set()
for name in manifests.WORKLOAD_FILES:
    spec = manifests.template(name)["spec"]["template"]["spec"]
    namespace = manifests.namespace_for(name)
    maps = {cm["metadata"]["name"]: cm["data"] for cm in manifests.public_configmaps(spec, namespace, config)}
    checked.update(maps)
    for volume in spec["volumes"]:
        if "hostPath" in volume:
            assert volume["hostPath"]["path"].startswith("/var/lib/poc/")
        ref = volume.get("configMap", {})
        if ref.get("name") in maps:
            assert maps[ref["name"]].keys() == {item["key"] for item in ref["items"]}
        if ref.get("name") == "scim-sql":
            init = maps["scim-sql"]["init.sql"]
            includes = {line.split()[1] for line in init.splitlines() if line.startswith("\\ir ")}
            mounted = {item["path"] for item in ref["items"] if item["path"].startswith("schema/")}
            assert includes == mounted, includes ^ mounted
assert checked == manifests.CONFIG_SOURCES.keys()
PY

mkdir "$fixture/full/scripts" "$fixture/full/.local"
cp scripts/export-config.sh "$fixture/full/scripts/"
printf 'local scratch\n' >"$fixture/full/.local/demo-accounts"
printf 'private scratch\n' >"$fixture/full/ad/mounts/private.key"
printf 'private scratch\n' >"$fixture/full/backstage/mounts/app-config.local.yaml"
bash "$fixture/full/scripts/export-config.sh" "$fixture/roundtrip"
test ! -e "$fixture/roundtrip/.local"
test ! -e "$fixture/roundtrip/ad/mounts/private.key"
test ! -e "$fixture/roundtrip/backstage/mounts/app-config.local.yaml"

keycloak_clients=keycloak/mounts/realms/world/clients
mkdir "$fixture/client-deploy"
git -C "$fixture/full" init -q
printf 'realm: world\nclients: []\n' >"$fixture/full/$keycloak_clients/new-app.yaml"
git -C "$fixture/full" add -- "$keycloak_clients"
printf 'private scratch\n' >"$fixture/full/$keycloak_clients/local-only.yaml"
bash "$fixture/full/scripts/export-config.sh" "$fixture/client-deploy"
test -f "$fixture/client-deploy/$keycloak_clients/new-app.yaml"
test ! -e "$fixture/client-deploy/$keycloak_clients/local-only.yaml"
python3 - "$fixture/client-deploy" <<'PY'
import sys
from pathlib import Path

from scripts.k8s import manifests

config = Path(sys.argv[1]).resolve()
pod = manifests.template("keycloak")["spec"]["template"]["spec"]
configmap, = manifests.public_configmaps(pod, "keycloak", config)
volume = next(v["configMap"] for v in pod["volumes"] if v["name"] == "run-configmaps-keycloak")
path = "realms/world/clients/new-app.yaml"
assert {"key": "client.new-app.yaml", "path": path} in volume["items"]
assert configmap["data"]["client.new-app.yaml"] == (config / "keycloak/mounts" / path).read_text()
assert "client.local-only.yaml" not in configmap["data"]
PY

(
  cp scripts/{codex-cloud,kind,lab,host}.sh "$fixture/full/scripts/"
  cp poc "$fixture/full/"
  # The launcher resolves the checkout physically. On macOS TMPDIR can be under /var -> /private/var.
  cd -P "$fixture/full"
  mkdir -p .local/{kind,codex-cloud} test
  export saved_config="$fixture/roundtrip"
  printf '%s\n' "$saved_config" >.local/kind/config-root
  env -u POC_PROVIDER DOCKER_CONTEXT=desktop-linux ./poc run bash -euc '
    test "$POC_PROVIDER" = kind
    test "$DOCKER_CONTEXT" = desktop-linux
    test "$POC_CONFIG_ROOT" = "$saved_config"
  '
  printf '%s\n' "$saved_config" >.local/codex-cloud/config-root
  POC_PROVIDER=codex-cloud DOCKER_CONTEXT=outer CONTAINER_ENGINE=unused ./poc run bash -euc '
    test "$POC_PROVIDER" = codex-cloud
    test -z "${DOCKER_CONTEXT:-}"
    test -z "${DOCKER_HOST+x}"
    test "$CONTAINER_ENGINE" = "$PWD/scripts/k8s/engine.py"
    test "$POC_CONFIG_ROOT" = "$saved_config"
    test "$1" = "one argument"
  ' check "one argument"
  if bash scripts/codex-cloud.sh run bash -c 'exit 42'; then exit 1; else test "$?" = 42; fi
  test "$(<.local/codex-cloud/config-root)" = "$saved_config"

  mkdir -p .local/codex-cloud/configs/moved
  printf '%s\n' "$PWD/local/codex-cloud/configs/moved" >.local/codex-cloud/config-root
  POC_PROVIDER=codex-cloud ./poc run bash -euc 'test "$POC_CONFIG_ROOT" = "$PWD/.local/codex-cloud/configs/moved"'
  printf '%s\n' "$saved_config" >.local/codex-cloud/config-root

  # Simulate an old mount after a partial deployment, and an edit since startup.
  export pod="$fixture/pod"
  mkdir "$pod"
  cp -R tests "$pod/"
  # The child Bash process running codex-cloud.sh calls this exported function.
  # shellcheck disable=SC2329
  docker() {
    [[ $* == *'exec -i deployment/tests -- sha256sum --check --quiet' ]] &&
      (cd "$pod" && sha256sum --check --quiet)
  }
  export -f docker
  for file in tests/verify_reload.py "$pod/tests/verify.py"; do
    printf '# changed\n' >>"$file"
    if bash scripts/codex-cloud.sh test >test.log 2>&1; then exit 1; fi
    grep -q "$(basename "$file"): FAILED" test.log
    grep -q 'Run ./poc up gateway-tests' test.log
    cp "$saved_config/tests/$(basename "$file")" "$file"
  done
)

mv "$fixture/full/ad/mounts/staff.psv" "$fixture/full/ad/mounts/staff.original.psv"
ln -s ../../.local/demo-accounts "$fixture/full/ad/mounts/staff.psv"
if bash "$fixture/full/scripts/export-config.sh" >"$fixture/blocked.tar" 2>"$fixture/blocked.log"; then
  printf 'Export followed a symlink in place of an allowlisted file.\n' >&2
  exit 1
fi
test ! -s "$fixture/blocked.tar"
grep -Fx 'Expected a regular file: ad/mounts/staff.psv' "$fixture/blocked.log"
printf 'Verified public config export and test source checks.\n'
