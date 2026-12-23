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
"$engine" install gateway-api-crds
"$engine" install envoy-gateway-crds
"$engine" install cert-manager-crds
"$engine" install cert-manager
"$engine" install external-secrets-crds
"$engine" install external-secrets
"$engine" init-api
"$engine" deploy --wait --timeout 240 toolbox
"$engine" exec -T -e "PORTAL_CATALOG_SOURCE=${PORTAL_CATALOG_SOURCE:-file}" \
  -e "RENEW_POC_KEYS=${RENEW_POC_KEYS:-0}" \
  -e "POC_LIMITS=${POC_LIMITS:-false}" -e "POC_GROUPER=${POC_GROUPER:-false}" \
  toolbox /usr/bin/setpriv --bounding-set=-all,+chown,+setgid,+setuid \
  /poc/.venv/bin/python -m bootstrap
"$engine" configure-api
"$engine" exec -T -e "POC_VAULTWARDEN=${POC_VAULTWARDEN:-false}" toolbox poc-init

stage=$(mktemp -d .local/.accounts.XXXXXXXX)
trap 'rm -rf "$stage"' EXIT
for file in keycloak-admin samba-admin demo-accounts; do
  "$engine" exec -T toolbox poc-runtime "$file" >"$stage/$file"
  mv "$stage/$file" ".local/$file"
done
)
