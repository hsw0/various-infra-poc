#!/bin/bash
# Stop the node by default. For a group, stop consumers before their dependencies.
set -euo pipefail
cd "$(dirname "$0")"
if (($# == 0)) || [[ $* == all ]]; then exec ./poc down; fi
if [[ -z ${CONTAINER_ENGINE:-} ]]; then exec ./poc stop "$@"; fi
engine=$CONTAINER_ENGINE
dashboards=(headlamp otel-collector otel-target-allocator aspire)
grouper=(backstage grouper-worker grouper-web scim-ui scim relay)
sso=("${dashboards[@]}" "${grouper[@]}" vault keycloak mock-idp mailpit)
limits=(tests rls mock-metrics valkey)
case "$*" in
  limits) services=("${limits[@]}") ;;
  dashboards) services=("${dashboards[@]}") ;;
  backstage) services=(backstage) ;;
  grouper) services=("${grouper[@]}") ;;
  vaultwarden) services=(vaultwarden) ;;
  openbao) services=(vault) ;;
  sso) services=("${sso[@]}") ;;
  ad) services=("${sso[@]}" ad) ;;
  extras) services=("${sso[@]}" ad vaultwarden postgres "${limits[@]}") ;;
  *) echo "Usage: $0 [limits|dashboards|backstage|grouper|sso|ad|vaultwarden|openbao|extras|all]" >&2; exit 2 ;;
esac
if [[ $* == sso || $* == ad ]]; then
  replicas=$("$engine" kubectl -n vaultwarden get deployment/vaultwarden --ignore-not-found -o 'jsonpath={.spec.replicas}')
  if [[ -z $replicas || $replicas == 0 ]]; then services+=(postgres); fi
fi
if [[ " ${services[*]} " == *" mock-metrics "* ]]; then
  "$engine" kubectl delete apiservice -l app.kubernetes.io/part-of=infra-poc --ignore-not-found
  "$engine" kubectl -n mock-metrics delete pods -l app.kubernetes.io/name=shedding-origin --ignore-not-found --timeout=120s
fi
exec "$engine" stop "${services[@]}"
