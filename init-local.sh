#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
engine=${CONTAINER_ENGINE:-docker}
build_flag=--build
if [[ ${POC_PREBUILT:-0} == 1 ]]; then build_flag=--no-build; fi
"$engine" compose up -d "$build_flag" --wait --wait-timeout 240 toolbox
# kcp waits just 60 seconds for the CA we generate below.
if [[ $build_flag == --build ]]; then "$engine" compose build gateway; fi
"$engine" compose up -d kcp
# Reconcile the workspace even if a previous attempt left a kubeconfig behind.
"$engine" compose exec -T -e "PORTAL_CATALOG_SOURCE=${PORTAL_CATALOG_SOURCE:-file}" \
  -e "POC_LIMITS=${POC_LIMITS:-false}" -e "POC_GROUPER=${POC_GROUPER:-false}" \
  toolbox /usr/bin/setpriv --bounding-set=-all,+chown,+setgid,+setuid \
  /poc/.venv/bin/python -m bootstrap
# Only the one-shot certgen process gets the workspace kubeconfig on stdin.
# The running Gateway keeps its own read-only access to Secrets.
"$engine" compose exec -T --user 10001:10001 toolbox kubectl config view --raw --minify |
  "$engine" compose run --rm --no-deps -T -e KUBECONFIG=/dev/stdin --entrypoint envoy-gateway \
    gateway certgen --disable-topology-injector
"$engine" compose exec -T --user 10001:10001 toolbox sh /poc/bootstrap/certs.sh
"$engine" compose exec -T toolbox poc-init

mkdir -p .local
chmod 700 .local
stage=$(mktemp -d .local/.accounts.XXXXXXXX)
trap 'rm -rf "$stage"' EXIT
for file in keycloak-admin samba-admin demo-accounts; do
  "$engine" compose exec -T toolbox poc-runtime "$file" >"$stage/$file"
  mv "$stage/$file" ".local/$file"
done
