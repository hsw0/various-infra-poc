#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
engine=${CONTAINER_ENGINE:-docker}
dc() { "$engine" compose "$@"; }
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
ad=false sso=false limits=false dashboards=false
if [[ $# == 1 && $1 == toolbox ]]; then
  exec "$engine" compose up -d --build --wait --wait-timeout 240 toolbox
fi
for group in "$@"; do
  case "$group" in
    core) ;;
    ad) ad=true ;;
    limits) limits=true ;;
    sso) sso=true ;;
    dashboards) dashboards=true ;;
    gateway-tests) dashboards=true limits=true ;;
    all) dashboards=true limits=true ad=true ;;
    *) echo "Usage: $0 [toolbox | core ad limits sso dashboards gateway-tests all]" >&2; exit 2 ;;
  esac
done
if $dashboards; then sso=true; fi

trap report_exit EXIT
progress init 'Prepare Toolbox and kcp'
./init-local.sh
runtime_env=$(toolbox env)
while IFS== read -r key value; do
  export "POC_$key=$value"
done <<<"$runtime_env"
unset runtime_env key value

progress core 'Start the gateway, extension and HTTPbun'
dc build extension
services=(gateway httpbun)
if $ad; then services+=(ad); fi
if $limits; then services+=(valkey); fi
dc up -d --wait --wait-timeout 240 "${services[@]}"

if $limits; then
  progress limits 'Start rate limiting and load shedding'
  dc build mock-metrics rls
  dc up -d --wait mock-metrics rls
fi
if $ad; then
  progress ad 'Provision directory users and groups from Toolbox'
  dc exec -T ad cat /var/lib/samba/private/tls/ca.pem | toolbox store-ad-ca
  dc exec -T toolbox /poc/.venv/bin/python -m bootstrap.directory
  dc exec -T ad sh -eu < ad/mounts/service-access.sh
fi
if $sso; then
  dc up -d --wait mock-idp
fi
if $dashboards; then
  progress dashboards 'Start Headlamp and Aspire'
  dc up -d --wait headlamp aspire
fi
printf '\nReady: %s\n' "${*:-core}" >&2
