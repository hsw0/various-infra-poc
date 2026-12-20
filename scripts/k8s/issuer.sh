#!/bin/sh
set -eu
# The API server resolves the issuer from the node, outside the Pod DNS domain.
ip=$1
host=$2
if ! grep -Fqx "$ip $host" /etc/hosts; then
    awk -v host="$host" '$2 != host' /etc/hosts >/tmp/poc-hosts
    printf '%s %s\n' "$ip" "$host" >>/tmp/poc-hosts
    # Docker bind-mounts this file, so update its contents in place.
    tee /etc/hosts </tmp/poc-hosts >/dev/null
fi
auth=/var/lib/poc/node/authentication.json
umask 077
tee "$auth.tmp" >/dev/null
if ! cmp -s "$auth.tmp" "$auth"; then
    mv "$auth.tmp" "$auth"
fi
