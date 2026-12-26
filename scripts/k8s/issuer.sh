#!/bin/sh
set -eu
node=/var/lib/poc/node
mapping=$node/issuer-host
auth=$node/authentication.json
umask 077

restore=false
if [ "${1-}" = --restore ]; then
    [ -f "$mapping" ] || exit 0
    read -r ip host <"$mapping"
    restore=true
else
    ip=$1
    host=$2
fi

# The API server resolves the issuer from the node, outside the Pod DNS domain.
if ! grep -Fqx "$ip $host" /etc/hosts; then
    awk -v host="$host" '$2 != host' /etc/hosts >"$node/hosts.tmp"
    printf '%s %s\n' "$ip" "$host" >>"$node/hosts.tmp"
    # Docker bind-mounts this file, so update its contents in place.
    tee /etc/hosts <"$node/hosts.tmp" >/dev/null
    rm "$node/hosts.tmp"
fi

if "$restore"; then exit 0; fi
printf '%s %s\n' "$ip" "$host" >"$mapping.tmp"
mv "$mapping.tmp" "$mapping"
tee "$auth.tmp" >/dev/null
if cmp -s "$auth.tmp" "$auth"; then
    rm "$auth.tmp"
else
    mv "$auth.tmp" "$auth"
fi
