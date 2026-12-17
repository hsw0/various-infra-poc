#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
fixture=$(mktemp -d)
trap 'rm -rf "$fixture"' EXIT
mkdir "$fixture/bin"
cp start.sh init-local.sh stop.sh "$fixture/"
mkdir -p "$fixture/ad/mounts"
touch "$fixture/ad/mounts/service-access.sh"

cat <<'ENGINE' >"$fixture/bin/engine"
#!/bin/sh
printf '%s\n' "$*" >>"$calls"
case "$*" in
  'compose up -d --build --wait --wait-timeout 240 toolbox')
    exit "${init_status:-0}"
    ;;
  'compose up -d kcp')
    if [ "${POC_PREBUILT:-0}" != 1 ]; then
      grep -Fxq 'compose build gateway' "$calls" || exit 48
    fi
    ;;
  'compose exec -T --user 10001:10001 toolbox kubectl config view --raw --minify')
    printf 'fixture-kubeconfig\n'
    ;;
  'compose run --rm --no-deps -T -e KUBECONFIG=/dev/stdin --entrypoint envoy-gateway gateway certgen --disable-topology-injector')
    grep -qx fixture-kubeconfig || exit 46
    exit "${certgen_status:-0}"
    ;;
  'compose exec -T toolbox poc-runtime env')
    printf 'POSTGRES_PASSWORD=fixture-password\n'
    ;;
  'compose exec -T toolbox poc-runtime catalog-pending')
    printf '%s\n' "${candidate:-false}"
    ;;
  'compose exec -T toolbox poc-runtime scim-directories.json')
    if grep -q -- '--promote' "$calls"; then printf 'published\n'; else printf 'active\n'; fi
    ;;
  *'/opt/poc/scim/init.sql')
    if grep -q -- '--promote' "$calls"; then
      test "$SCIM_DIRECTORIES" = published
    else
      test "$SCIM_DIRECTORIES" = active
    fi
    ;;
  'compose exec -T toolbox poc-runtime inactive')
    printf '%s\n' "${inactive_status:-false}"
    ;;
  *'/opt/poc/employment.sql')
    printf '%s\n' "${paused_status:-f}"
    ;;
  *"to_regclass('ext.portal_workflow_applications')"*)
    printf '%s\n' "${installed:-f}"
    ;;
  *'/run/grouper/scripts/employment.gsh'*)
    grep -qx 'compose stop grouper-worker' "$calls" || exit 50
    ;;
  *'/run/grouper/scripts/scim-accounts.gsh'*)
    grep -q 'up -d .*grouper-worker scim-ui' "$calls" || exit 51
    ;;
  *'/run/grouper/scripts/seed.gsh'*)
    exit "${seed_status:-0}"
    ;;
  *'/poc/bootstrap/kcp.sh --promote')
    grep -q '/run/grouper/scripts/seed.gsh' "$calls" || exit 49
    ;;
  'compose up -d --wait --wait-timeout 240 gateway httpbun'*)
    test "$POC_POSTGRES_PASSWORD" = fixture-password
    ;;
  'compose up -d --no-build --no-deps --wait --wait-timeout 300 grouper-worker')
    [ "$POC_GROUPER_LOADER" = directory ] || exit 56
    grep -q 'python -m bootstrap.directory$' "$calls" || exit 44
    grep -q 'exec -T -e PORTAL_GROUPS=.* ad sh -eu$' "$calls" || exit 45
    grep -q '/opt/poc/init-db.sql$' "$calls" || exit 52
    if [ "${POC_PREBUILT:-0}" != 1 ]; then
      grep -Fxq 'compose build grouper-web' "$calls" || exit 53
    fi
    ;;
  'compose exec -T postgres psql -XqAt -U postgres -d grouper -v ON_ERROR_STOP=1 -v since='*)
    grep -q 'OTHER_JOB_adConsistencyGuidInitializer'
    printf '%s\n' "${identity_status:-SUCCESS}"
    ;;
  'compose up -d --build --no-deps keycloak mock-idp'|'compose up -d --no-build --no-deps keycloak mock-idp')
    grep -q 'compose up .*--no-deps --wait --wait-timeout 300 grouper-worker' "$calls" || exit 54
    grep -q -- '-v since=' "$calls" || exit 57
    exit "${kc_status:-0}"
    ;;
  'compose exec -T toolbox poc-runtime wait-grouper')
    grep -q 'up .*--wait --wait-timeout 300 scim relay grouper-web scim-ui$' "$calls" || exit 58
    ;;
  'compose exec -T toolbox poc-runtime wait-scim-ui')
    grep -q '/run/grouper/scripts/seed.gsh' "$calls"
    ;;
esac
ENGINE
chmod +x "$fixture/bin/engine"
export CONTAINER_ENGINE="$fixture/bin/engine"
export calls="$fixture/calls"

if command -v flock >/dev/null; then
  mkdir -p "$fixture/.local"
  (
    exec 9<"$fixture/.local"
    flock -n 9
    for script in start.sh init-local.sh; do
      if "$fixture/$script" >"$fixture/out" 2>"$fixture/err"; then exit 1; fi
      grep -q 'Another deployment' "$fixture/err"
      test ! -s "$calls"
    done
  )
fi

export init_status=42
status=0
"$fixture/start.sh" >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 42
grep -Fx 'Startup stopped at [init] (exit 42)' "$fixture/err"
if grep -q 'Ready:' "$fixture/out" "$fixture/err"; then exit 1; fi

export init_status=0
status=0
certgen_status=47 "$fixture/start.sh" >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 47
if grep -q 'bootstrap/certs.sh' "$calls"; then exit 1; fi

: >"$calls"
status=0
identity_status=ERROR "$fixture/start.sh" sso >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 1
if grep -q 'keycloak mock-idp' "$calls"; then exit 1; fi
grep -Fx 'Startup stopped at [identity] (exit 1)' "$fixture/err"

export kc_status=43
status=0
"$fixture/start.sh" sso >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 43
test "$(tail -1 "$calls")" = 'compose up -d --build --no-deps keycloak mock-idp'
grep -Fx 'Startup stopped at [sso] (exit 43)' "$fixture/err"

export kc_status=0
: >"$calls"
"$fixture/start.sh" all >"$fixture/out" 2>"$fixture/err"
test "$(find "$fixture/.local" -type f | wc -l | tr -d ' ')" = 3
grep -Fx 'Ready: all' "$fixture/err"
grep -q 'python -m bootstrap$' "$calls"
grep -q 'poc-runtime wait-backstage' "$calls"

run_group() {
  : >"$calls"
  "$fixture/start.sh" "$@" >"$fixture/out" 2>"$fixture/err"
}
check_bootstrap() {
  grep 'python -m bootstrap$' "$calls" | grep -Fq " -e POC_LIMITS=$1 -e POC_GROUPER=$2 "
}
run_group toolbox
test "$(wc -l <"$calls")" -eq 1
run_group
check_bootstrap false false
test "$(grep -cx 'compose build gateway' "$calls")" = 1
grep -q 'toolbox sh /poc/bootstrap/certs.sh$' "$calls"
grep -q 'gateway httpbun$' "$calls"
if grep -Ev 'poc-runtime' "$calls" | grep -Eq 'valkey|rls|keycloak|postgres|backstage'; then exit 1; fi
run_group limits
check_bootstrap true false
grep -q 'mock-metrics rls$' "$calls"
if grep -Eq 'postgres|mock-idp|backstage' "$calls"; then exit 1; fi
run_group grouper
check_bootstrap false true
test "$(grep -cx 'compose build grouper-web' "$calls")" = 1
if grep -qE 'run .*grouper-web|ad-consistency-guid[.]gsh' "$calls"; then exit 1; fi
grep -q 'gsh.sh -lightWeightProfile -runarg .*scripts/bootstrap.gsh.*scripts/seed.gsh' "$calls"
grep -q '/opt/poc/licenses.sql$' "$calls"
if grep -Eq 'valkey|rls|backstage' "$calls"; then exit 1; fi
run_group backstage
check_bootstrap false true
if grep -Eq 'employment.gsh|scim-accounts.gsh' "$calls"; then exit 1; fi
inactive_status=true run_group backstage
grep -q 'employment.gsh' "$calls"
grep -q 'scim-accounts.gsh' "$calls"
paused_status=t run_group backstage
if grep -q 'stop grouper-worker' "$calls"; then exit 1; fi
grep -q 'scim-accounts.gsh' "$calls"
if grep -q -- '--promote' "$calls"; then exit 1; fi
candidate=true run_group backstage
test "$(grep -c -- '--promote' "$calls")" = 1
test "$(grep -c '/opt/poc/scim/init.sql' "$calls")" = 2
test "$(grep -c 'keycloak/reconcile.sh' "$calls")" = 2
: >"$calls"
status=0
candidate=true seed_status=45 "$fixture/start.sh" backstage >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 45
test "$(grep -c '/opt/poc/scim/init.sql' "$calls")" = 1
if grep -q -- '--promote' "$calls"; then exit 1; fi
test "$(grep -c 'keycloak/reconcile.sh' "$calls")" = 1
for installed in t f; do
  : >"$calls"
  status=0
  candidate=true installed="$installed" inactive_status=true seed_status=45 "$fixture/start.sh" backstage \
    >"$fixture/out" 2>"$fixture/err" || status=$?
  test "$status" = 45
  if grep -q -- '--promote' "$calls"; then exit 1; fi
  if [[ $installed == t ]]; then
    grep -q 'employment.gsh' "$calls"
    grep -q 'scim-accounts.gsh' "$calls"
  elif grep -Eq 'employment.gsh|scim-accounts.gsh' "$calls"; then exit 1
  fi
done
run_group gateway-tests
check_bootstrap true false
grep -q 'headlamp aspire$' "$calls"
grep -q 'mock-metrics rls$' "$calls"
if grep -Eq 'seed.gsh|backstage' "$calls"; then exit 1; fi
POC_PREBUILT=1 run_group all
check_bootstrap true true
grep -q 'gateway certgen --disable-topology-injector$' "$calls"
if grep -Eq 'compose build | --build ' "$calls"; then exit 1; fi
grep -q 'up -d --no-build --wait --wait-timeout 240 toolbox$' "$calls"
grep -q 'up -d --no-build --no-deps keycloak mock-idp$' "$calls"
grep -q 'up -d --no-build --no-deps backstage$' "$calls"
"$fixture/stop.sh" limits
test "$(tail -1 "$calls")" = 'compose stop rls mock-metrics valkey'
