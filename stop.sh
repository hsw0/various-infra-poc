#!/bin/bash
# Keep the core running. Stop consumers before their shared dependencies.
set -euo pipefail
cd "$(dirname "$0")"
engine=${CONTAINER_ENGINE:-docker}
dashboards=(headlamp aspire)
sso=("${dashboards[@]}" mock-idp)
limits=(rls mock-metrics valkey)
case "${*:-extras}" in
  limits) services=("${limits[@]}") ;;
  dashboards) services=("${dashboards[@]}") ;;
  sso) services=("${sso[@]}") ;;
  extras|all) services=("${sso[@]}" "${limits[@]}") ;;
  *) echo "Usage: $0 [limits|dashboards|sso|extras]" >&2; exit 2 ;;
esac
exec "$engine" compose stop "${services[@]}"
