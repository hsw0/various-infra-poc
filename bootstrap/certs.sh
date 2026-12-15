#!/bin/sh
set -eu
umask 077

# Host Envoy, the xDS server and RLS must all trust the same CA.
for secret in envoy-gateway envoy envoy-rate-limit; do
    dir=/resources/certs/$secret
    if [ "$secret" = envoy-rate-limit ]; then dir=/run/secrets/rls; fi
    mkdir -m 0750 -p "$dir"
    for key in ca.crt tls.crt tls.key; do
        kubectl -n envoy-gateway-system get secret "$secret" \
            -o go-template="{{index .data \"$key\" | base64decode}}" > "$dir/$key.tmp"
        test -s "$dir/$key.tmp"
        chmod 0640 "$dir/$key.tmp"
        mv "$dir/$key.tmp" "$dir/$key"
    done
done
