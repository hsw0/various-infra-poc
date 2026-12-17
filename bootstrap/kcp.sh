#!/bin/sh
set -eu
umask 077
api=https://kcp.poc.svc.cluster.local/clusters/root
admin=/var/lib/kcp/admin.kubeconfig
export KUBECONFIG=/var/lib/poc/kube/admin.kubeconfig

for manifest in /run/configmaps/kcp/workspace.yaml /run/configmaps/kcp/access.yaml /run/configmaps/resource/system.yml; do
    if [ ! -f "$manifest" ] || [ ! -r "$manifest" ]; then
        echo "Cannot read $manifest. Check the bind mounts and POC_CONFIG_ROOT (docs/poc-infra.md)." >&2
        exit 1
    fi
done

# The generated serving certificate has a localhost SAN and a per-installation CA.
echo "Waiting for the kcp Workspace API at $api"
wait4x exec --quiet --timeout 60s "kubectl --kubeconfig=$admin --server=$api \
    --tls-server-name=localhost --request-timeout=3s get --raw=/apis/tenancy.kcp.io/v1alpha1/workspaces" || {
    echo "Cannot query the kcp Workspace API at $api with $admin" >&2
    exit 1
}
kubectl --kubeconfig="$admin" config view --raw --minify > "$KUBECONFIG"
kubectl config set-cluster root --server="$api" --tls-server-name=localhost
kubectl apply -f /run/configmaps/kcp/workspace.yaml
kubectl wait --for=jsonpath='{.status.phase}'=Ready workspace/gateway --timeout=60s
cluster=$(kubectl get workspace gateway -o jsonpath='{.spec.cluster}')
test -n "$cluster"
kubectl apply -f /run/configmaps/kcp/metrics-endpoint-crd.yaml
kubectl wait --for=condition=Established crd/metricsendpointslices.extension.envoygateway.syscall.io --timeout=60s
kubectl apply -f /run/configmaps/kcp/metrics-export.yaml
kubectl config set-cluster root --server="$api:gateway" --tls-server-name=localhost
kubectl apply --server-side -f /poc/crds -f /run/configmaps/kcp/crds
kubectl wait --for=condition=Established crd --all --timeout=60s
kubectl apply -f /run/configmaps/kcp/access.yaml

# Give EG only its service account, never the toolbox's admin credentials.
ns=envoy-gateway-system
kubectl config set-credentials gateway --token="$(kubectl -n "$ns" create token gateway --duration=720h)"
kubectl config set-context gateway --cluster=root --user=gateway
kubectl --context=gateway config view --raw --minify > /resources/eg.kubeconfig

kubectl -n poc create token gateway-errors --duration=720h > /extension-keys/token
kubectl config view --raw --minify --flatten -o jsonpath='{.clusters[0].cluster.certificate-authority-data}' \
    | base64 -d > /extension-keys/ca.crt
test -s /extension-keys/ca.crt
# Headlamp gets the workspace endpoint and CA only. Envoy supplies each user's ID token.
install -d -m 0750 /resources/headlamp
(
    export KUBECONFIG=/resources/headlamp/kubeconfig.tmp
    kubectl config set-cluster gateway --server="$api:gateway" --tls-server-name=localhost \
        --certificate-authority=/extension-keys/ca.crt --embed-certs
    kubectl config set-credentials viewer
    kubectl config set-context gateway --cluster=gateway --user=viewer --namespace=poc
    kubectl config use-context gateway
    chmod 0640 "$KUBECONFIG"
    mv "$KUBECONFIG" /resources/headlamp/kubeconfig
)
sh /poc/bootstrap/metrics.sh "$cluster"
kubectl -n poc create configmap gateway-errors --from-file=errors.lua=/run/configmaps/errors.lua \
    --dry-run=client -o yaml > /var/lib/poc/kube/errors.yaml
kubectl apply --server-side -f /var/lib/poc/kube/errors.yaml
# Only reconcile routes, their backends and user bindings from this checkout.
# Keep the previous inventory until both apply and cleanup succeed.
inventory=/var/lib/kcp/poc-resources
yq -N 'select(
  (.metadata.namespace == "poc" and (.kind == "HTTPRoute" or .kind == "Backend" or
    .kind == "BackendTrafficPolicy" or .kind == "EnvoyExtensionPolicy")) or
  (.kind == "ClusterRoleBinding" and .subjects[0].kind == "User")
) | .kind + "/" + .metadata.name' /run/configmaps/kcp/access.yaml /run/configmaps/resource/*.y*ml > "$inventory.tmp"
sort -u "$inventory.tmp" > "$inventory.new"
kubectl apply --server-side -f /resources/credentials -f /run/configmaps/resource
if [ -s "$inventory" ]; then
    comm -23 "$inventory" "$inventory.new" > "$inventory.tmp"
    xargs -r kubectl -n poc delete --ignore-not-found < "$inventory.tmp"
else
    # An existing standalone workspace predates the inventory.
    kubectl -n poc delete --ignore-not-found httproute/local-idp \
        envoyextensionpolicy/idp-discovery backendtrafficpolicy/local-idp
    kubectl delete --ignore-not-found clusterrolebinding/mock-alice-admin
fi
mv "$inventory.new" "$inventory"
rm -f "$inventory.tmp"

# kcp rotates its local admin credential on restart. Publish only a workspace
# service account to the interactive context, as for the other clients.
toolbox_token=$(kubectl -n poc create token toolbox --duration=720h)
kubectl config set-credentials toolbox --token="$toolbox_token"
kubectl config set-context toolbox --cluster=root --user=toolbox --namespace=poc
kubectl --context=toolbox config view --raw --minify > /var/lib/poc/kube/kubeconfig.tmp
mv /var/lib/poc/kube/kubeconfig.tmp /var/lib/poc/kube/kubeconfig
rm -f "$KUBECONFIG"
