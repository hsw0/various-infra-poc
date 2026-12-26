#!/bin/bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
mkdir -p .local
chmod 700 .local
# start.sh sources this file, keeping the checkout lock until promotion finishes.
# A second initialization must not replace a candidate being checked by Grouper.
source scripts/host.sh
exec 9>>.local/start.lock
lock_fd 9 'Another deployment is running in this checkout.'
(
engine=${CONTAINER_ENGINE:?Use ./start.sh to prepare the Kubernetes node}
"$engine" exec -T -e "PORTAL_CATALOG_SOURCE=${PORTAL_CATALOG_SOURCE:-file}" \
  -e "RENEW_POC_KEYS=${RENEW_POC_KEYS:-0}" \
  -e "POC_GROUPER=${POC_GROUPER:-false}" \
  toolbox /usr/bin/setpriv --bounding-set=-all,+chown,+setgid,+setuid \
  /poc/.venv/bin/python -m bootstrap
"$engine" provision catalog

stage=$(mktemp -d .local/.accounts.XXXXXXXX)
trap 'rm -rf "$stage"' EXIT
{
  "$engine" exec -T toolbox poc-runtime demo-accounts
  "$engine" exec -T toolbox poc-runtime samba-admin |
    awk '$1 == "admin" && NF == 2 {print "admin@example.org", $2; found=1} END {exit !found}'
  "$engine" exec -T toolbox poc-runtime keycloak-admin
} >"$stage/demo-accounts"
mv "$stage/demo-accounts" .local/demo-accounts
rm -f .local/samba-admin .local/keycloak-admin
)
