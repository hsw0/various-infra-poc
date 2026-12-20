#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
engine=${CONTAINER_ENGINE:-docker}
dc() { "$engine" compose "$@"; }
build_flag=--build
if [[ ${POC_PREBUILT:-0} == 1 ]]; then build_flag=--no-build; fi
build() { if [[ $build_flag == --build ]]; then dc build "$@"; fi; }
up() {
  if [[ $build_flag == --no-build ]]; then dc up --no-build "$@"; else dc up "$@"; fi
}
toolbox() { dc exec -T toolbox poc-runtime "$@"; }
wait_for_directory() {
  # Never assign GUIDs during setup. Wait for a scheduled pass after AD provisioning.
  local since status deadline
  since=$(dc exec -T postgres psql -XqAt -U postgres -c 'select now()')
  if [[ -z $(dc ps --status running -q grouper-worker) || -z $(dc ps --status running -q grouper-web) ]]; then
    POC_GROUPER_LOADER=directory dc up -d --no-build --no-deps --wait --wait-timeout 300 grouper-worker
  fi
  deadline=$((SECONDS + 180))
  while ((SECONDS < deadline)); do
    status=$(dc exec -T postgres psql -XqAt -U postgres -d grouper -v ON_ERROR_STOP=1 -v since="$since" <<'SQL'
SELECT to_regclass('grouper.grouper_loader_log') IS NOT NULL AS ready \gset
\if :ready
SELECT status FROM grouper.grouper_loader_log
 WHERE job_name = 'OTHER_JOB_adConsistencyGuidInitializer'
   AND started_time >= (:'since'::timestamptz AT TIME ZONE 'UTC') AND ended_time IS NOT NULL
 ORDER BY started_time DESC LIMIT 1;
\endif
SQL
)
    case "$status" in
      SUCCESS) return ;;
      ''|WARNING|STARTED) sleep 3 ;;
      *) echo "AD GUID job ended with $status. Check the Grouper daemon log." >&2; return 1 ;;
    esac
  done
  echo 'Waiting for the scheduled AD GUID job timed out. Check its cron, scope and change limit.' >&2
  return 1
}
sync_directories() {
  local SCIM_DIRECTORIES
  SCIM_DIRECTORIES=$(toolbox scim-directories.json)
  export SCIM_DIRECTORIES
  dc exec -T -e SCIM_DIRECTORIES postgres psql -X -U postgres -v ON_ERROR_STOP=1 -f /opt/poc/scim/init.sql
}
reconcile_employment() {
  local paused
  paused=$(dc exec -T postgres psql -XqAt -U postgres -v ON_ERROR_STOP=1 -f /opt/poc/employment.sql)
  if [[ $inactive == true ]]; then
    progress employment 'Close pending requests and return employee access'
    # A worker may already hold a completed approval in memory. Do not let
    # it reapply that membership after the employee has left.
    dc stop grouper-worker
    dc exec -T grouper-web "$gsh" -lightWeightProfile -runarg \
      'evaluate(new File("/run/grouper/scripts/employment.gsh"))'
  fi
  up -d --wait --wait-timeout 300 grouper-worker scim-ui
  toolbox wait-scim-ui
  if [[ $inactive == true || $paused == t ]]; then
    # Keep provisioning running so a delayed group removal can finish even
    # if the account cannot yet be reactivated.
    progress accounts 'Reconcile service accounts for leave, departure and return'
    dc exec -T grouper-web "$gsh" -lightWeightProfile -runarg \
      'evaluate(new File("/run/grouper/scripts/scim-accounts.gsh"))'
  fi
}
progress() {
  task=$1
  printf '\n[%s] %s\n' "$1" "$2" >&2
}
report_exit() {
  status=$?
  if [[ -n $deployment_lock_dir ]]; then rmdir "$deployment_lock_dir"; fi
  if ((status)); then printf "Startup stopped at [%s] (exit %s)\n" "$task" "$status" >&2; fi
}

# Groups are additive. Only start dependencies needed by the selected demos.
ad=false sso=false limits=false dashboards=false grouper=false backstage=false
if [[ $# == 1 && $1 == toolbox ]]; then
  exec "$engine" compose up -d "$build_flag" --wait --wait-timeout 240 toolbox
fi
for group in "$@"; do
  case "$group" in
    core) ;;
    ad) ad=true ;;
    limits) limits=true ;;
    sso) sso=true ;;
    dashboards) dashboards=true ;;
    gateway-tests) dashboards=true limits=true ;;
    grouper) grouper=true ;;
    backstage) backstage=true ;;
    all) dashboards=true limits=true backstage=true ;;
    *) echo "Usage: $0 [toolbox | core ad limits sso dashboards gateway-tests grouper backstage all]" >&2; exit 2 ;;
  esac
done
if $backstage; then grouper=true; fi
if $grouper || $dashboards; then sso=true; fi
if $sso; then ad=true; fi

deployment_lock_dir=
trap report_exit EXIT
progress init 'Prepare Toolbox and kcp'
POC_LIMITS="$limits" POC_GROUPER="$grouper" source ./init-local.sh
runtime_env=$(toolbox env)
while IFS='=' read -r key value; do
  export "POC_$key=$value"
done <<<"$runtime_env"
unset runtime_env key value

progress core 'Start the gateway, extension and HTTPbun'
build extension
services=(gateway httpbun)
if $ad; then services+=(ad); fi
if $sso; then services+=(postgres mail); fi
if $limits; then services+=(valkey); fi
up -d --wait --wait-timeout 240 "${services[@]}"

if $limits; then
  progress limits 'Start rate limiting and load shedding'
  build mock-metrics rls
  up -d --wait mock-metrics rls
fi
if $ad; then
  progress ad 'Provision directory users and groups from Toolbox'
  dc exec -T ad cat /var/lib/samba/private/tls/ca.pem | toolbox store-ad-ca
  dc exec -T toolbox /poc/.venv/bin/python -m bootstrap.directory
  portal_groups=$(toolbox application-groups)
  dc exec -T -e "PORTAL_GROUPS=$portal_groups" ad sh -eu < "${POC_CONFIG_ROOT:-.}/ad/mounts/service-access.sh"
fi
if $sso; then
  progress database 'Prepare missing roles and databases'
  dc exec -T postgres psql -X -U postgres -v ON_ERROR_STOP=1 -f /opt/poc/init-db.sql
  progress identity 'Wait for the scheduled AD identity check'
  build grouper-web
  wait_for_directory
  progress sso 'Start Keycloak and its demo login provider'
  dc up -d "$build_flag" --no-deps keycloak mock-idp
  toolbox wait-keycloak
  dc exec -T keycloak bash /run/configmaps/keycloak/reconcile.sh
  toolbox verify-issuers
fi
if $dashboards; then
  progress dashboards 'Start Headlamp and Aspire'
  up -d --wait headlamp aspire
fi
if $grouper; then
  progress grouper 'Start Grouper, SCIM and relay'
  sync_directories
  build relay
  # Provisioning jobs need the groups and license tables created below.
  # Let one local health check initialize pac4j before the Gateway starts polling the login redirect.
  up -d --wait --wait-timeout 300 scim relay grouper-web scim-ui
  progress seed 'Load directory groups, permissions and approval workflows'
  gsh=/opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh
  toolbox wait-grouper
  catalog_pending=$(toolbox catalog-pending)
  inactive=$(toolbox inactive)
  seed_exit=0
  export SCIM_PROPOSAL
  SCIM_PROPOSAL=$(toolbox scim-proposal) &&
    dc exec -T -e SCIM_PROPOSAL postgres psql -X -U postgres -v ON_ERROR_STOP=1 -f /opt/poc/scim/check.sql || seed_exit=$?
  if ((seed_exit == 0)); then
    # Compile the scripts together in one Grouper session.
    dc exec -T grouper-web "$gsh" -lightWeightProfile -runarg \
      'evaluate(new File("/run/grouper/scripts/bootstrap.gsh")); evaluate(new File("/run/grouper/scripts/seed.gsh"))' || seed_exit=$?
  fi
  if ((seed_exit)); then
    # AD may already have suspended staff. A rejected policy must not prevent
    # revocation against the last published catalog of an existing installation.
    if [[ $catalog_pending == true && $inactive == true ]]; then
      installed=$(dc exec -T postgres psql -XqAt -U postgres -d grouper -v ON_ERROR_STOP=1 -c \
        "select to_regclass('ext.portal_workflow_applications') is not null
          and to_regclass('ext.portal_seat_requests') is not null
          and to_regclass('license.comparison') is not null")
      if [[ $installed == t ]]; then
        echo 'Keeping the deployed catalog for employment changes. Check reviewer handover before retrying.' >&2
        reconcile_employment
      fi
    fi
    task=seed
    exit "$seed_exit"
  fi
  dc exec -T postgres psql -X -U postgres -v ON_ERROR_STOP=1 -f /opt/poc/licenses.sql
  dc exec -T postgres psql -X -U postgres -v ON_ERROR_STOP=1 -f /opt/poc/seat-requests.sql
  dc exec -T postgres psql -X -U postgres -v ON_ERROR_STOP=1 -f /opt/poc/workflow-notifications.sql
  if [[ $catalog_pending == true ]]; then
    progress publish 'Publish the approved application routes, clients and catalog'
    dc exec -T --user 10001:10001 toolbox sh /poc/bootstrap/kcp.sh --promote
    dc exec -T toolbox poc-init
    sync_directories
    dc exec -T keycloak bash /run/configmaps/keycloak/reconcile.sh
    toolbox verify-issuers
  fi
  reconcile_employment
fi
if $backstage; then
  progress backstage 'Start Backstage'
  dc exec -T postgres psql -X -U postgres -v ON_ERROR_STOP=1 -f /opt/poc/backstage.sql
  dc up -d "$build_flag" --no-deps backstage
  toolbox wait-backstage
fi
printf '\nReady: %s\n' "${*:-core}" >&2
