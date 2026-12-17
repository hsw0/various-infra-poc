#!/bin/sh
set -eu
# Publish the virtual API in root, leaving the default context in root:gateway.
root_api=$1
root_kubectl() { kubectl --server="$root_api" --tls-server-name=localhost "$@"; }
cluster=$(root_kubectl get workspace gateway -o jsonpath='{.spec.cluster}')
test -n "$cluster"
root_kubectl apply -f /run/configmaps/kcp/metrics-endpoint-crd.yaml
root_kubectl wait --for=condition=Established crd/metricsendpointslices.extension.envoygateway.syscall.io --timeout=60s
root_kubectl apply -f /run/configmaps/kcp/metrics-export.yaml

kubectl apply -f /run/configmaps/kcp/metrics.yaml
kubectl wait --for=condition=Ready apibinding/mock-metrics --timeout=60s
kubectl -n poc create token cpu-reader --duration=720h > /client/cpu-reader.token
cp /extension-keys/ca.crt /client/kcp.crt
cp /client/cpu-reader.token /client/kcp.crt /run/secrets/

# Scope the mock to this logical cluster without sharing kcp credentials.
first=$(kubectl -n poc get pod origin-a -o jsonpath='{.metadata.uid}')
second=$(kubectl -n poc get pod origin-b -o jsonpath='{.metadata.uid}')
jq -n --arg cluster "$cluster" --arg a "$first" --arg b "$second" \
    '{cluster: $cluster, pods: {"origin-a": $a, "origin-b": $b}}' > /metrics/pool.tmp
mv /metrics/pool.tmp /metrics/pool.json

kubectl apply -f - <<EOF
apiVersion: discovery.k8s.io/v1
kind: EndpointSlice
metadata:
  namespace: poc
  name: shedding-origin
  labels:
    kubernetes.io/service-name: shedding-origin
    endpointslice.kubernetes.io/managed-by: poc.localhost
addressType: IPv4
endpoints:
  - addresses:
      - "192.0.2.1"
    conditions:
      ready: true
    targetRef: {kind: Pod, name: origin-a, uid: "$first"}
  - addresses:
      - "192.0.2.2"
    conditions:
      ready: true
    targetRef: {kind: Pod, name: origin-b, uid: "$second"}
EOF
