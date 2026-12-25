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
case "$*" in
  install*|deploy*) echo 'Workloads must be owned by Flux' >&2; exit 59 ;;
  *'python -m bootstrap') exit "${init_status:-0}" ;;
  wire-runtime)
    grep -Fxq 'provision catalog' "$calls" || exit 46
    exit "${runtime_status:-0}"
    ;;
  'wire-runtime --init-grouper')
    grep -Fq 'psql -f scim/check.sql' "$calls" || exit 60
    exit "${seed_status:-0}"
    ;;
  'kubectl -n grouper get deployment/grouper-worker --ignore-not-found -o name')
    if [ "${no_worker:-false}" != true ]; then echo deployment.apps/grouper-worker; fi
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
    grep -Fxq enable-provisioning "$calls" || exit 51
    ;;
  *'/run/grouper/scripts/seed.gsh'*)
    exit "${seed_status:-0}"
    ;;
  *'bootstrap.sync_access --promote')
    grep -q '/run/grouper/scripts/seed.gsh' "$calls" || exit 49
    ;;
  'wait grouper-worker')
    if grep -Eq '^wait (postgres|ad)$' "$calls"; then exit 44; fi
    grep -q 'exec -T -e PORTAL_GROUPS=.* ad sh -eu$' "$calls" || exit 45
    grep -Fxq 'provision database directory' "$calls" || exit 52
    grep -Fxq 'provision catalog' "$calls" || exit 53
    ;;
  *'job=OTHER_JOB_adConsistencyGuidInitializer')
    grep -Fq "job_name = :'job'"
    printf '%s\n' "${identity_status:-SUCCESS}"
    ;;
  *'job=OTHER_JOB_directoryGroups')
    grep -Fxq enable-provisioning "$calls" || exit 51
    grep -Fq "job_name = :'job'"
    printf '%s\n' "${access_status:-SUCCESS}"
    ;;
  'wait keycloak')
    grep -Eq -- '-v since=|^wire-runtime --init-grouper$' "$calls" || exit 57
    exit "${kc_status:-0}"
    ;;
  'wait scim grouper-web scim-ui') exit "${grouper_status:-0}" ;;
  'wait backstage')
    grep -Eq '/run/grouper/scripts/seed.gsh|^wire-runtime --init-grouper$' "$calls" || exit 55
    grep -Fxq 'provision database directory' "$calls" || exit 56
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

start_fixture() {
  local workloads
  workloads=$(python3 -m scripts.k8s.runtime "${1:-core}")
  "$fixture/start.sh" "$workloads"
}
export init_status=42
status=0
start_fixture >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 42
grep -Fx 'Startup stopped at [init] (exit 42)' "$fixture/err"
if grep -q 'Ready:' "$fixture/out" "$fixture/err"; then exit 1; fi

export init_status=0
status=0
runtime_status=47 start_fixture >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 47

: >"$calls"
status=0
identity_status=ERROR start_fixture sso >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 1
if grep -q 'keycloak/reconcile.sh' "$calls"; then exit 1; fi
grep -Fx 'Startup stopped at [identity] (exit 1)' "$fixture/err"

: >"$calls"
status=0
access_status=ERROR start_fixture vaultwarden >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 1
grep -Fx 'Startup stopped at [access] (exit 1)' "$fixture/err"

export kc_status=43
status=0
start_fixture sso >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 43
test "$(tail -1 "$calls")" = 'wait keycloak'
grep -Fx 'Startup stopped at [sso] (exit 43)' "$fixture/err"

export kc_status=0
: >"$calls"
start_fixture all >"$fixture/out" 2>"$fixture/err"
test "$(find "$fixture/.local" -type f ! -name start.lock | wc -l | tr -d ' ')" = 1
test "$(<"$fixture/.local/demo-accounts")" = $'alice@example.org fixture-user\nadmin@example.org fixture-domain-admin\npoc-admin fixture-keycloak-admin'
test "$(grep -Fxc wire-runtime "$calls")" = 1
test "$(grep -n 'create secret generic keycloak-keytab' "$calls" | cut -d: -f1)" -lt "$(grep -n '^wire-runtime$' "$calls" | cut -d: -f1)"
grep -q 'python -m bootstrap$' "$calls"
grep -q 'poc-runtime wait-backstage' "$calls"

run_group() {
  : >"$calls"
  start_fixture "$@" >"$fixture/out" 2>"$fixture/err" || {
    cat "$fixture/err" >&2
    return 1
  }
}
check_bootstrap() {
  grep 'python -m bootstrap$' "$calls" | grep -Fq " -e POC_GROUPER=$1 "
  test "$(grep -Fxc 'provision catalog' "$calls")" = 1
}
run_group toolbox
test ! -s "$calls"
run_group
check_bootstrap false
test "$(grep -c 'python -m bootstrap$' "$calls")" = 1
if grep -Ev 'poc-runtime' "$calls" | grep -Eq 'valkey|rls|keycloak|postgres|backstage'; then exit 1; fi
run_group ad
grep -Fxq 'provision directory' "$calls"
if grep -Eq 'wait postgres|provision database' "$calls"; then exit 1; fi
run_group limits
check_bootstrap false
if grep -Eq 'postgres|mock-idp|backstage' "$calls"; then exit 1; fi
run_group grouper
check_bootstrap true
test "$(grep -Fxc 'enable-provisioning' "$calls")" = 1
test "$(grep -Fxc 'wait scim grouper-web scim-ui' "$calls")" = 1
if grep -qE 'run .*grouper-web|ad-consistency-guid[.]gsh' "$calls"; then exit 1; fi
grep -q 'gsh.sh -lightWeightProfile -runarg .*scripts/bootstrap.gsh.*scripts/seed.gsh' "$calls"
grep -Fxq 'provision workflows' "$calls"
if grep -Eq 'valkey|rls|backstage' "$calls"; then exit 1; fi
no_worker=true run_group backstage
test "$(grep -Fxc 'wire-runtime --init-grouper' "$calls")" = 1
test "$(grep -Fxc 'enable-provisioning' "$calls")" = 1
if grep -Eq 'wait grouper-worker|job=OTHER_JOB_adConsistencyGuidInitializer|scripts/seed.gsh' "$calls"; then exit 1; fi
awk '/^provision workflows$/ {schema=1} /^enable-provisioning$/ {if (!schema) exit 1; started=1}
     /^wait scim grouper-web scim-ui$/ {if (!started) exit 1; checked=1} END {if (!checked) exit 1}' "$calls"
: >"$calls"
status=0
no_worker=true seed_status=48 start_fixture grouper >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 48
if grep -Eq 'provision workflows|enable-provisioning|wait keycloak' "$calls"; then exit 1; fi
run_group backstage
check_bootstrap true
test "$(grep -Fxc 'provision database directory' "$calls")" = 1
test "$(grep -Fxc 'wait scim grouper-web scim-ui' "$calls")" = 1
if grep -Eq 'employment.gsh|scim-accounts.gsh' "$calls"; then exit 1; fi
run_group openbao
check_bootstrap true
grep -Fxq 'exec -T toolbox poc-runtime verify-issuers' "$calls"
if grep -Fxq 'wait backstage' "$calls"; then exit 1; fi
no_worker=true inactive_status=true run_group backstage
if grep -q -- '--init-grouper' "$calls"; then exit 1; fi
grep -q 'employment.gsh' "$calls"
grep -q 'scim-accounts.gsh' "$calls"
paused_status=t run_group backstage
if grep -q 'stop grouper-worker' "$calls"; then exit 1; fi
grep -q 'scim-accounts.gsh' "$calls"
if grep -q -- '--promote' "$calls"; then exit 1; fi
no_worker=true candidate=true run_group backstage
if grep -q -- '--init-grouper' "$calls"; then exit 1; fi
test "$(grep -c -- '--promote' "$calls")" = 1
test "$(grep -Fxc 'provision promote' "$calls")" = 1
test "$(grep -Fxc 'wire-runtime --catalog-only' "$calls")" = 1
if grep -Fxq 'provision scim' "$calls"; then exit 1; fi
test "$(grep -Fxc 'exec -T toolbox poc-runtime verify-issuers' "$calls")" = 1
test "$(grep -Fxc 'exec -T keycloak bash /run/configmaps/keycloak/reconcile.sh --integrations-only' "$calls")" = 1
test "$(grep -Fxc 'exec -T keycloak bash /run/configmaps/keycloak/reconcile.sh --catalog-only' "$calls")" = 1
scim_token_changes=true candidate=true run_group backstage
test "$(grep -Fxc 'provision scim' "$calls")" = 1
awk '/--promote/ {published=1} /provision (database directory|scim)$/ {if (published) after++; else before++}
     END {exit !(before == 1 && after == 1)}' "$calls"
test "$(grep -c 'keycloak/reconcile.sh' "$calls")" = 2
: >"$calls"
status=0
candidate=true seed_status=45 start_fixture backstage >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 45
if grep -Fxq 'provision scim' "$calls"; then exit 1; fi
if grep -q -- '--promote' "$calls"; then exit 1; fi
test "$(grep -c 'keycloak/reconcile.sh' "$calls")" = 1
for installed in t f; do
  : >"$calls"
  status=0
  candidate=true installed="$installed" inactive_status=true seed_status=45 start_fixture backstage \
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
check_bootstrap false
if grep -Eq 'seed.gsh|backstage' "$calls"; then exit 1; fi
run_group all
check_bootstrap true
grep -Fqx 'wait keycloak' "$calls"
grep -Fqx 'wait backstage' "$calls"
test "$(grep -Fxc 'provision database directory' "$calls")" = 1
test "$(grep -Fxc 'enable-provisioning' "$calls")" = 1
: >"$calls"
status=0
grouper_status=64 start_fixture knative >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 64
grep -Fx 'Startup stopped at [grouper] (exit 64)' "$fixture/err"
if grep -q 'enable-provisioning' "$calls"; then exit 1; fi

"$fixture/stop.sh" limits
test "$(tail -1 "$calls")" = 'stop tests rls mock-metrics valkey'
