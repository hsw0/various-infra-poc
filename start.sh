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
progress() {
  task=$1
  printf '\n[%s] %s\n' "$1" "$2" >&2
}
report_exit() {
  status=$?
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

trap report_exit EXIT
progress init 'Prepare Toolbox and kcp'
POC_LIMITS="$limits" POC_GROUPER="$grouper" ./init-local.sh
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
  dc exec -T ad sh -eu < "${POC_CONFIG_ROOT:-.}/ad/mounts/service-access.sh"
fi
if $sso; then
  progress database 'Prepare missing roles and databases'
  dc exec -T postgres psql -X -U postgres -v ON_ERROR_STOP=1 -f /opt/poc/init-db.sql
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
  dc exec -T postgres psql -X -U postgres -v ON_ERROR_STOP=1 -f /opt/poc/scim/init.sql
  build grouper-web relay
  up -d scim relay grouper-web grouper-worker scim-ui
  progress seed 'Load directory groups, permissions and approval workflows'
  gsh=/opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh
  toolbox wait-grouper
  dc exec -T grouper-web "$gsh" /run/grouper/scripts/bootstrap.gsh
  dc exec -T grouper-web "$gsh" /run/grouper/scripts/seed.gsh
  dc exec -T postgres psql -X -U postgres -v ON_ERROR_STOP=1 -f /opt/poc/workflow-notifications.sql
  up -d --wait --wait-timeout 300 grouper-worker scim-ui
  toolbox wait-scim-ui
fi
if $backstage; then
  progress backstage 'Start Backstage'
  dc exec -T postgres psql -X -U postgres -v ON_ERROR_STOP=1 -f /opt/poc/backstage.sql
  dc up -d "$build_flag" --no-deps backstage
  toolbox wait-backstage
fi
printf '\nReady: %s\n' "${*:-core}" >&2
