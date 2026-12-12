#!/bin/sh
set -eu
umask 077
api=https://kcp.poc.svc.cluster.local/clusters/root
admin=/var/lib/kcp/admin.kubeconfig
export KUBECONFIG=/tmp/admin.kubeconfig

for manifest in /run/configmaps/kcp/workspace.yaml /run/configmaps/kcp/access.yaml; do
    if [ ! -f "$manifest" ] || [ ! -r "$manifest" ]; then
        echo "Cannot read $manifest. Check the bind mounts and POC_CONFIG_ROOT (docs/poc-infra.md)." >&2
        exit 1
    fi
done

# The generated serving certificate has a localhost SAN and a per-installation CA.
for i in $(seq 1 60); do
    if [ -s "$admin" ] && kubectl --kubeconfig="$admin" --server="$api" \
        --tls-server-name=localhost --request-timeout=3s get \
        --raw=/apis/tenancy.kcp.io/v1alpha1/workspaces >/dev/null 2>&1; then
        break
    fi
    if [ "$i" = 60 ]; then
        echo "Cannot reach the kcp root workspace at $api" >&2
        exit 1
    fi
    sleep 1
done
kubectl --kubeconfig="$admin" config view --raw --minify > "$KUBECONFIG"
kubectl config set-cluster root --server="$api" --tls-server-name=localhost
kubectl apply -f /run/configmaps/kcp/workspace.yaml
kubectl wait --for=jsonpath='{.status.phase}'=Ready workspace/gateway --timeout=60s
kubectl config set-cluster root --server="$api:gateway" --tls-server-name=localhost
kubectl apply --server-side -f /poc/crds -f /run/configmaps/kcp/crds
kubectl wait --for=condition=Established crd --all --timeout=60s
kubectl apply -f /run/configmaps/kcp/access.yaml
