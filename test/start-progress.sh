#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
fixture=$(mktemp -d)
trap 'rm -rf "$fixture"' EXIT
mkdir "$fixture/bin"
cp start.sh init-local.sh stop.sh "$fixture/"
mkdir "$fixture/scripts"
cp scripts/host.sh "$fixture/scripts/"
mkdir -p "$fixture/ad/mounts"
touch "$fixture/ad/mounts/service-access.sh"

cat <<'ENGINE' >"$fixture/bin/engine"
#!/bin/sh
printf '%s\n' "$*" >>"$calls"
require_overlap() {
  [ "${parallel_probe:-false}" = true ] || return 0
  touch "$calls.$1"
  attempts=0
  while [ "$attempts" -lt 50 ]; do
    [ ! -f "$calls.$2" ] || return 0
    sleep 0.1
    attempts=$((attempts + 1))
  done
  exit 61
}
case "$*" in
  'deploy --wait --timeout 240 toolbox')
    exit "${init_status:-0}"
    ;;
  'install envoy-gateway')
    grep -Fxq configure-api "$calls" || exit 46
    grep -Fxq 'install envoy-gateway-crds' "$calls" || exit 45
    require_overlap gateway directory
    exit "${controller_status:-0}"
    ;;
  'exec -T toolbox poc-runtime env')
    printf 'POSTGRES_PASSWORD=fixture-password\n'
    ;;
  'exec -T toolbox poc-runtime demo-accounts')
    printf 'alice@example.org fixture-user\n'
    ;;
  'exec -T toolbox poc-runtime samba-admin')
    printf 'admin fixture-domain-admin\n'
    ;;
  'exec -T toolbox poc-runtime keycloak-admin')
    printf 'poc-admin fixture-keycloak-admin\n'
    ;;
  'exec -T toolbox poc-runtime catalog-pending')
    printf '%s\n' "${candidate:-false}"
    ;;
  'exec -T toolbox poc-runtime scim-directory-revision')
    if [ "${scim_token_changes:-false}" = true ] && grep -q -- '--promote' "$calls"; then
      printf '%s\n' promoted
    else
      printf '%s\n' current
    fi
    ;;
  'exec -T postgres '*)
    echo "Application initialization must run in Toolbox" >&2
    exit 58
    ;;
  'exec -T toolbox poc-runtime inactive')
    printf '%s\n' "${inactive_status:-false}"
    ;;
  'exec -T toolbox poc-runtime psql -f grouper/employment.sql -qAt')
    printf '%s\n' "${paused_status:-f}"
    ;;
  *"to_regclass('ext.portal_workflow_applications')"*)
    printf '%s\n' "${installed:-f}"
    ;;
  *'/run/grouper/scripts/employment.gsh'*)
    grep -qx 'stop grouper-worker' "$calls" || exit 50
    ;;
  *'/run/grouper/scripts/scim-accounts.gsh'*)
    [ "$(grep -Fxc 'deploy --wait --timeout 300 grouper-worker' "$calls")" -eq 2 ] || exit 51
    ;;
  *'/run/grouper/scripts/seed.gsh'*)
    exit "${seed_status:-0}"
    ;;
  *'/poc/bootstrap/policies.sh --promote')
    grep -q '/run/grouper/scripts/seed.gsh' "$calls" || exit 49
    ;;
  'deploy --wait --timeout 240 eg-extension httpbun'*)
    test "$POC_POSTGRES_PASSWORD" = fixture-password
    ;;
  'exec -T toolbox /poc/.venv/bin/python -m bootstrap.directory')
    require_overlap directory gateway
    ;;
  'deploy --wait --timeout 300 grouper-worker')
    if [ "${POC_GROUPER_LOADER:-}" = directory ]; then
      grep -q 'python -m bootstrap.directory$' "$calls" || exit 44
      grep -q 'exec -T -e PORTAL_GROUPS=.* ad sh -eu$' "$calls" || exit 45
      grep -Fxq 'exec -T toolbox poc-runtime psql -f grouper/init.sql' "$calls" || exit 52
      grep -Fxq 'exec -T toolbox poc-runtime psql -f keycloak/init.sql' "$calls" || exit 53
    elif [ "${parallel_probe:-false}" = true ]; then
      [ -f "$calls.knative-ready" ] || exit 63
    fi
    ;;
  'exec -T toolbox poc-runtime psql -qAt -d grouper -v since='*)
    grep -q 'OTHER_JOB_adConsistencyGuidInitializer'
    printf '%s\n' "${identity_status:-SUCCESS}"
    ;;
  'deploy --wait --timeout 420 keycloak mock-idp')
    grep -q 'deploy --wait --timeout 300 grouper-worker' "$calls" || exit 54
    grep -q -- '-v since=' "$calls" || exit 57
    exit "${kc_status:-0}"
    ;;
  'deploy-rabbitmq')
    require_overlap rabbitmq grouper
    touch "$calls.rabbitmq-ready"
    ;;
  'deploy-knative')
    [ -f "$calls.rabbitmq-ready" ] || exit 62
    [ "${knative_status:-0}" -eq 0 ] || exit "$knative_status"
    touch "$calls.knative-ready"
    ;;
  'deploy --wait --timeout 300 scim grouper-web scim-ui')
    require_overlap grouper rabbitmq
    ;;
  'deploy --wait relay')
    [ -f "$calls.knative-ready" ] || exit 65
    ;;
  'deploy-notification-sources')
    grep -Fxq 'deploy --wait relay' "$calls" || exit 66
    ;;
  'exec -T toolbox poc-runtime wait-grouper')
    grep -Fxq 'deploy --wait --timeout 300 scim grouper-web scim-ui' "$calls" || exit 58
    ;;
  'exec -T toolbox poc-runtime wait-scim-ui')
    grep -q '/run/grouper/scripts/seed.gsh' "$calls"
    ;;
esac
ENGINE
chmod +x "$fixture/bin/engine"
export CONTAINER_ENGINE="$fixture/bin/engine"
export calls="$fixture/calls"

mkdir -p "$fixture/.local"
(
  source scripts/host.sh
  exec 9>>"$fixture/.local/start.lock"
  lock_fd 9 'Failed to lock the test checkout.'
  for script in start.sh init-local.sh; do
    if "$fixture/$script" >"$fixture/out" 2>"$fixture/err"; then exit 1; fi
    grep -q 'Another deployment' "$fixture/err"
    test ! -s "$calls"
  done
)

export init_status=42
status=0
"$fixture/start.sh" >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 42
grep -Fx 'Startup stopped at [init] (exit 42)' "$fixture/err"
if grep -q 'Ready:' "$fixture/out" "$fixture/err"; then exit 1; fi

export init_status=0
status=0
controller_status=47 "$fixture/start.sh" >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 47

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
test "$(tail -1 "$calls")" = 'deploy --wait --timeout 420 keycloak mock-idp'
grep -Fx 'Startup stopped at [sso] (exit 43)' "$fixture/err"

export kc_status=0
: >"$calls"
"$fixture/start.sh" all >"$fixture/out" 2>"$fixture/err"
test "$(find "$fixture/.local" -type f ! -name start.lock | wc -l | tr -d ' ')" = 1
test "$(<"$fixture/.local/demo-accounts")" = $'alice@example.org fixture-user\nadmin@example.org fixture-domain-admin\npoc-admin fixture-keycloak-admin'
grep -Fx 'Ready: all' "$fixture/err"
grep -q 'python -m bootstrap$' "$calls"
grep -q 'poc-runtime wait-backstage' "$calls"

run_group() {
  : >"$calls"
  "$fixture/start.sh" "$@" >"$fixture/out" 2>"$fixture/err" || {
    cat "$fixture/err" >&2
    return 1
  }
}
check_bootstrap() {
  grep 'python -m bootstrap$' "$calls" | grep -Fq " -e POC_LIMITS=$1 -e POC_GROUPER=$2 "
}
run_group toolbox
test "$(wc -l <"$calls")" -eq 1
run_group
check_bootstrap false false
test "$(grep -E '^(install .*crds|install cert-manager|install external-secrets|init-api)$' "$calls")" = $'install gateway-api-crds\ninstall envoy-gateway-crds\ninstall cert-manager-crds\ninstall cert-manager\ninstall external-secrets-crds\ninstall external-secrets\ninit-api'
grep -q 'eg-extension httpbun$' "$calls"
if grep -Ev 'poc-runtime' "$calls" | grep -Eq 'valkey|rls|keycloak|postgres|backstage'; then exit 1; fi
run_group limits
check_bootstrap true false
grep -q 'eg-extension httpbun tests$' "$calls"
grep -q 'mock-metrics rls$' "$calls"
if grep -Eq 'postgres|mock-idp|backstage' "$calls"; then exit 1; fi
run_group grouper
check_bootstrap false true
test "$(grep -Fxc 'deploy --wait --timeout 300 grouper-worker' "$calls")" = 2
test "$(grep -c '^deploy .*scim-ui$' "$calls")" = 1
if grep -qE 'run .*grouper-web|ad-consistency-guid[.]gsh' "$calls"; then exit 1; fi
grep -q 'gsh.sh -lightWeightProfile -runarg .*scripts/bootstrap.gsh.*scripts/seed.gsh' "$calls"
grep -Fxq 'exec -T toolbox poc-runtime psql -f grouper/licenses.sql' "$calls"
if grep -Eq 'valkey|rls|backstage' "$calls"; then exit 1; fi
run_group backstage
check_bootstrap false true
grep -Fxq 'exec -T toolbox poc-runtime psql -f backstage/init.sql' "$calls"
test "$(grep -Fxc 'deploy-notification-sources' "$calls")" = 1
if grep -Eq 'employment.gsh|scim-accounts.gsh' "$calls"; then exit 1; fi
run_group openbao
check_bootstrap false true
awk '/^exec -T toolbox poc-runtime verify-issuers$/ { verified=NR }
     /^install vault$/ { openbao=NR }
     END { exit !(verified && verified < openbao) }' "$calls"
if grep -Fxq 'deploy backstage' "$calls"; then exit 1; fi
inactive_status=true run_group backstage
grep -q 'employment.gsh' "$calls"
grep -q 'scim-accounts.gsh' "$calls"
paused_status=t run_group backstage
if grep -q 'stop grouper-worker' "$calls"; then exit 1; fi
grep -q 'scim-accounts.gsh' "$calls"
if grep -q -- '--promote' "$calls"; then exit 1; fi
candidate=true run_group backstage
test "$(grep -c -- '--promote' "$calls")" = 1
test "$(grep -Fxc 'exec -T toolbox poc-init --catalog-only' "$calls")" = 1
test "$(grep -Fxc 'exec -T toolbox poc-runtime psql -f scim/init.sql' "$calls")" = 1
test "$(grep -Fxc 'exec -T toolbox poc-runtime verify-issuers' "$calls")" = 1
test "$(grep -Fxc 'exec -T keycloak bash /run/configmaps/keycloak/reconcile.sh' "$calls")" = 1
test "$(grep -Fxc 'exec -T keycloak bash /run/configmaps/keycloak/reconcile.sh --catalog-only' "$calls")" = 1
scim_token_changes=true candidate=true run_group backstage
test "$(grep -Fxc 'exec -T toolbox poc-runtime psql -f scim/init.sql' "$calls")" = 2
awk '/--promote/ {published=1} /psql -f scim\/init.sql/ {if (published) after++; else before++}
     END {exit !(before == 1 && after == 1)}' "$calls"
test "$(grep -c 'keycloak/reconcile.sh' "$calls")" = 2
: >"$calls"
status=0
candidate=true seed_status=45 "$fixture/start.sh" backstage >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 45
test "$(grep -Fxc 'exec -T toolbox poc-runtime psql -f scim/init.sql' "$calls")" = 1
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
grep -qx 'install headlamp' "$calls"
awk '/^deploy --wait aspire$/ { dashboard=NR }
     /^install otel-collector$/ { collector=NR }
     END { exit !(dashboard && dashboard < collector) }' "$calls"
grep -q 'mock-metrics rls$' "$calls"
if grep -Eq 'seed.gsh|backstage' "$calls"; then exit 1; fi
POC_PREBUILT=1 run_group all
check_bootstrap true true
grep -qx 'install valkey' "$calls"
grep -qx 'install envoy-gateway' "$calls"
grep -q 'deploy --wait --timeout 240 toolbox$' "$calls"
grep -Fxq 'deploy --wait --timeout 420 keycloak mock-idp' "$calls"
grep -q 'deploy backstage$' "$calls"
rm -f "$calls.rabbitmq-ready" "$calls.knative-ready"
parallel_probe=true run_group all
test -f "$calls.knative-ready"
grep -Fx 'Ready: all' "$fixture/err"

: >"$calls"
status=0
knative_status=64 "$fixture/start.sh" knative >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 64
grep -Fx 'Startup stopped at [knative] (exit 64)' "$fixture/err"
if grep -Eq 'Ready:|Startup stopped at \[(core|sso|grouper)\]' "$fixture/err" ||
  [[ $(grep -Fxc 'deploy --wait --timeout 300 grouper-worker' "$calls") != 1 ]]; then exit 1; fi

"$fixture/stop.sh" limits
test "$(tail -1 "$calls")" = 'stop tests rls mock-metrics valkey'
