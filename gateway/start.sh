#!/bin/sh
set -eu
base=/run/configmaps/resource
if [ ! -r "$base" ] || [ ! -x "$base" ]; then
    echo "Cannot list $base. Check config/resource permissions for UID 10001 and the SELinux label." >&2
    exit 1
fi
for file in /run/configmaps/config.yaml "$base/system.yml" "$base/oidc-local.yaml"; do
    if [ ! -f "$file" ] || [ ! -r "$file" ]; then
        echo "Expected a readable file at $file. Check bind mounts on the container host (see POC_CONFIG_ROOT in README.md)." >&2
        exit 1
    fi
done
envoy-gateway version
envoy --version
mkdir -m 0700 -p /run/eg /run/eg/control
mkdir -m 0750 -p /run/secrets/rls
envoy-gateway certgen --local --config-home /run/eg/config
# The offline controller seeds its own CA. Use the certgen identity for Envoy -> RLS too.
(
    umask 077
    printf '%s\n' 'apiVersion: v1' 'kind: Secret' 'type: kubernetes.io/tls' \
        'metadata:' '  name: envoy' '  namespace: envoy-gateway-system' 'data:'
    for cert_file in ca.crt tls.crt tls.key; do
        printf '  %s: ' "$cert_file"
        base64 -w 0 "/run/eg/config/certs/envoy/$cert_file"
        printf '\n'
    done
) > /run/eg/control/envoy.yaml
for cert_file in ca.crt tls.crt tls.key; do
    install -m 0640 "/run/eg/config/certs/envoy-rate-limit/$cert_file" /run/secrets/rls/
done
exec envoy-gateway server --config-path /run/configmaps/config.yaml
