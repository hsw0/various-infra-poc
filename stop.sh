#!/bin/bash
# Keep the core running. Stop consumers before their shared dependencies.
set -euo pipefail
cd "$(dirname "$0")"
engine=${CONTAINER_ENGINE:-docker}
dashboards=(headlamp aspire)
sso=("${dashboards[@]}" scim-ui scim keycloak mock-idp mail postgres)
limits=(rls mock-metrics valkey)
case "${*:-extras}" in
  limits) services=("${limits[@]}") ;;
  dashboards) services=("${dashboards[@]}") ;;
  sso) services=("${sso[@]}") ;;
  ad) services=("${sso[@]}" ad) ;;
  extras|all) services=("${sso[@]}" ad "${limits[@]}") ;;
  *) echo "Usage: $0 [limits|dashboards|sso|ad|extras]" >&2; exit 2 ;;
esac
exec "$engine" compose stop "${services[@]}"
