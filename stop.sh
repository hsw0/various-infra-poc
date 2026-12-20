#!/bin/bash
# Keep the core running. Stop consumers before their shared dependencies.
set -euo pipefail
cd "$(dirname "$0")"
engine=${CONTAINER_ENGINE:-$PWD/scripts/k8s/engine.py}
dashboards=(headlamp aspire)
grouper=(backstage grouper-worker grouper-web scim-ui scim relay)
sso=("${dashboards[@]}" "${grouper[@]}" keycloak mock-idp mailpit postgres)
limits=(tests rls mock-metrics valkey)
case "${*:-extras}" in
  limits) services=("${limits[@]}") ;;
  dashboards) services=("${dashboards[@]}") ;;
  backstage) services=(backstage) ;;
  grouper) services=("${grouper[@]}") ;;
  sso) services=("${sso[@]}") ;;
  ad) services=("${sso[@]}" ad) ;;
  extras|all) services=("${sso[@]}" ad "${limits[@]}") ;;
  *) echo "Usage: $0 [limits|dashboards|backstage|grouper|sso|ad|extras]" >&2; exit 2 ;;
esac
if [[ " ${services[*]} " == *" mock-metrics "* ]]; then
  "$engine" kubectl delete apiservice -l app.kubernetes.io/part-of=infra-poc --ignore-not-found
  "$engine" kubectl -n mock-metrics delete pods -l app.kubernetes.io/name=shedding-origin --ignore-not-found --timeout=120s
fi
exec "$engine" stop "${services[@]}"
