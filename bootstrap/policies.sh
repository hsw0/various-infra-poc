#!/bin/sh
set -eu
umask 077
state=/var/lib/poc/kube
tools=$state/tools.yaml
# Both bootstrap and interactive kubectl use the Pod's rotating ServiceAccount token.
/poc/.venv/bin/python -m bootstrap.sync_access "$@"
if [ "${POC_LIMITS:-false}" = true ]; then
    kubectl -n poc-gateway create secret generic valkey-acl --from-file=/valkey/users.acl --dry-run=client -o yaml |
        kubectl apply --server-side -f -
fi
kubectl -n poc-gateway create configmap gateway-errors --from-file=errors.lua=/run/configmaps/errors.lua \
    --dry-run=client -o yaml > /var/lib/poc/kube/errors.yaml
kubectl apply --server-side -f /var/lib/poc/kube/errors.yaml
# Only reconcile routes, their backends, and tool policies from this checkout.
# Keep the previous inventory until both apply and cleanup succeed.
inventory=$state/poc-resources
yq -N 'select(
  (.metadata.namespace == "poc-gateway" and (.kind == "HTTPRoute" or .kind == "Backend" or
    .kind == "BackendTrafficPolicy" or .kind == "EnvoyExtensionPolicy" or
    (.kind == "SecurityPolicy" and .metadata.name == "tool-*")))
) | .kind + "/" + .metadata.name' /run/configmaps/gateway/*/*.yml "$tools" > "$inventory.tmp"
sort -u "$inventory.tmp" > "$inventory.new"
set -- -f /resources/credentials
for file in /run/configmaps/gateway/*/*.yml; do
    set -- "$@" -f "$file"
done
if [ -s "$tools" ]; then set -- "$@" -f "$tools"; fi
kubectl apply --server-side "$@"
if [ -s "$inventory" ]; then
    comm -23 "$inventory" "$inventory.new" > "$inventory.tmp"
    xargs -r kubectl -n poc-gateway delete --ignore-not-found < "$inventory.tmp"
fi
mv "$inventory.new" "$inventory"
rm -f "$inventory.tmp"
