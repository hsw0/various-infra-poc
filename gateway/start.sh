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
mkdir -m 0700 -p /run/eg
envoy-gateway certgen --local --config-home /run/eg/config
exec envoy-gateway server --config-path /run/configmaps/config.yaml
