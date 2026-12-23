#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ -z ${CONTAINER_ENGINE:-} ]]; then
  exec ./poc up "$@"
fi
lab() { "$CONTAINER_ENGINE" "$@"; }
deploy() { lab deploy "$@"; }
toolbox() { lab exec -T toolbox poc-runtime "$@"; }
wait_for_directory() {
  # Never assign GUIDs during setup. Wait for a scheduled pass after AD provisioning.
  local since status deadline
  since=$(toolbox psql -qAt -c 'select now()')
  if [[ -z $(lab running grouper-worker) || -z $(lab running grouper-web) ]]; then
    POC_GROUPER_LOADER=directory deploy --wait --timeout 300 grouper-worker
  fi
  deadline=$((SECONDS + 180))
  while ((SECONDS < deadline)); do
    status=$(toolbox psql -qAt -d grouper -v since="$since" <<'SQL'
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
reconcile_employment() {
  local paused
  paused=$(toolbox psql -f grouper/employment.sql -qAt)
  if [[ $inactive == true ]]; then
    progress employment 'Close pending requests and return employee access'
    # A worker may already hold a completed approval in memory. Do not let
    # it reapply that membership after the employee has left.
    lab stop grouper-worker
    lab exec -T grouper-web "$gsh" -lightWeightProfile -runarg \
      'evaluate(new File("/run/grouper/scripts/employment.gsh"))'
  fi
  deploy --wait --timeout 300 grouper-worker scim-ui
  toolbox wait-scim-ui
  if [[ $inactive == true || $paused == t ]]; then
    # Keep provisioning running so a delayed group removal can finish even
    # if the account cannot yet be reactivated.
    progress accounts 'Reconcile service accounts for leave, departure and return'
    lab exec -T grouper-web "$gsh" -lightWeightProfile -runarg \
      'evaluate(new File("/run/grouper/scripts/scim-accounts.gsh"))'
  fi
}
progress() {
  task=$1
  printf '\n[%s] %s\n' "$1" "$2" >&2
}
report_exit() {
  status=$?
  if ((status)); then printf "Startup stopped at [%s] (exit %s)\n" "$task" "$status" >&2; fi
}

# Start only the dependencies of the selected demo.
ad=false sso=false limits=false dashboards=false grouper=false backstage=false vaultwarden=false rabbitmq=false knative=false
if [[ $# == 1 && $1 == toolbox ]]; then
  exec "$CONTAINER_ENGINE" deploy --wait --timeout 240 toolbox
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
    vaultwarden) vaultwarden=true ;;
    rabbitmq) rabbitmq=true ;;
    knative) knative=true ;;
    all) dashboards=true limits=true backstage=true vaultwarden=true knative=true ;;
    *) echo "Usage: $0 [toolbox | core ad limits sso dashboards gateway-tests grouper backstage vaultwarden rabbitmq knative all]" >&2; exit 2 ;;
  esac
done
if $knative; then rabbitmq=true; fi
if $backstage || $vaultwarden || $rabbitmq; then grouper=true; fi
if $grouper || $dashboards; then sso=true; fi
if $sso; then ad=true; fi

trap report_exit EXIT
progress init 'Prepare Toolbox and the Kubernetes API'
POC_LIMITS="$limits" POC_GROUPER="$grouper" POC_VAULTWARDEN="$vaultwarden" source ./init-local.sh
runtime_env=$(toolbox env)
while IFS='=' read -r key value; do
  export "POC_$key=$value"
done <<<"$runtime_env"
unset runtime_env key value

progress core 'Start Envoy Gateway, eg-extension and HTTPbun'

services=(eg-extension httpbun)
if $ad; then services+=(ad); fi
if $sso || $vaultwarden; then services+=(postgres); fi
if $sso; then services+=(mailpit); fi
if $limits; then services+=(tests); fi
deploy --wait --timeout 240 "${services[@]}"
if $limits; then lab install valkey; fi
lab install envoy-gateway

if $dashboards || $knative; then
  progress telemetry 'Start OpenTelemetry Collector and Aspire'
  deploy --wait aspire otel-collector
fi
if $limits; then
  progress limits 'Start rate limiting and load shedding'

  deploy --wait mock-metrics rls
fi
if $ad; then
  progress ad 'Provision directory users and groups from Toolbox'
  lab exec -T toolbox /poc/.venv/bin/python -m bootstrap.directory
  portal_groups=$(toolbox application-groups)
  lab exec -T -e "PORTAL_GROUPS=$portal_groups" ad sh -eu < "${POC_CONFIG_ROOT:-.}/ad/mounts/service-access.sh"
fi
if $sso; then
  # No keytab is written to the node filesystem or passed on a command line.
  lab exec -T ad cat /run/secrets/keytabs/keycloak.keytab |
    lab exec -T toolbox kubectl -n keycloak create secret generic keycloak-keytab \
      --from-file=keycloak.keytab=/dev/stdin --dry-run=client -o json |
    lab exec -T toolbox kubectl apply --server-side -f -
  progress database 'Prepare application roles and databases from Toolbox'
  toolbox psql -f grouper/init.sql
  toolbox psql -f keycloak/init.sql
  progress identity 'Wait for the scheduled AD identity check'

  wait_for_directory
  progress sso 'Start Keycloak and its demo login provider'
  deploy --wait keycloak mock-idp
  lab exec -T keycloak bash /run/configmaps/keycloak/reconcile.sh
  toolbox verify-issuers
fi
if $rabbitmq; then
  progress rabbitmq 'Start RabbitMQ'
  lab deploy-rabbitmq
fi
if $knative; then
  progress knative 'Start Knative Serving and Eventing'
  lab deploy-knative
fi
if $dashboards; then
  progress dashboards 'Start Headlamp'
  lab install headlamp
fi
if $grouper; then
  progress grouper 'Start Grouper, SCIM and relay'
  toolbox psql -f scim/init.sql

  # Provisioning jobs need the groups and license tables created below.
  # Let one local health check initialize pac4j before the Gateway starts polling the login redirect.
  deploy --wait --timeout 300 scim relay grouper-web scim-ui
  progress seed 'Load directory groups, permissions and approval workflows'
  gsh=/opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh
  toolbox wait-grouper
  catalog_pending=$(toolbox catalog-pending)
  inactive=$(toolbox inactive)
  seed_exit=0
  toolbox psql -f scim/check.sql || seed_exit=$?
  if ((seed_exit == 0)); then
    # Compile the scripts together in one Grouper session.
    lab exec -T grouper-web "$gsh" -lightWeightProfile -runarg \
      'evaluate(new File("/run/grouper/scripts/bootstrap.gsh")); evaluate(new File("/run/grouper/scripts/seed.gsh"))' || seed_exit=$?
  fi
  if ((seed_exit)); then
    # AD may already have suspended staff. A rejected policy must not prevent
    # revocation against the last published catalog of an existing installation.
    if [[ $catalog_pending == true && $inactive == true ]]; then
      installed=$(toolbox psql -qAt -d grouper -c \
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
  toolbox psql -f grouper/licenses.sql
  toolbox psql -f grouper/seat-requests.sql
  toolbox psql -f grouper/workflow-notifications.sql
  if [[ $catalog_pending == true ]]; then
    progress publish 'Publish the approved application routes, clients and catalog'
    lab exec -T --user 10001:10001 toolbox sh /poc/bootstrap/policies.sh --promote
    lab exec -T toolbox poc-init
    toolbox psql -f scim/init.sql
    deploy --wait --timeout 300 keycloak grouper-web relay
    lab exec -T keycloak bash /run/configmaps/keycloak/reconcile.sh
    toolbox verify-issuers
  fi
  reconcile_employment
fi
if $vaultwarden; then
  progress vaultwarden 'Start Vaultwarden'
  toolbox psql -f vaultwarden/init.sql
  deploy --wait vaultwarden
fi
if $backstage; then
  progress backstage 'Start Backstage'
  toolbox psql -f backstage/init.sql
  deploy backstage
  toolbox wait-backstage
fi
printf '\nReady: %s\n' "${*:-core}" >&2
