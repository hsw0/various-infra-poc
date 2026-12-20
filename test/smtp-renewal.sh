#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
# Exercise the Toolbox function without mounting or modifying the live credentials.
# shellcheck source=/dev/null
source <(awk '/^prepare_smtp\(\)/,/^\)$/' bootstrap/bin/poc-init)
# Reproduce the Toolbox working directory, where mailpit/mounts is mounted as mailpit.
ln -s "$PWD/mailpit/mounts" "$root/mailpit"
cd "$root"
prepare_smtp "$root"
accounts=$(sha256sum "$root"/smtp/{users,keycloak,grouper})
cert=$root/smtp/mailpit.crt
key=$root/smtp/mailpit.key
openssl x509 -in "$cert" -noout -checkend $((1824 * 86400))
chmod 0600 "$cert" "$key"
openssl req -x509 -newkey rsa:2048 -nodes -days 90 -config mailpit/smtp-cert.cnf \
  -keyout "$key" -out "$cert"
prepare_smtp "$root"
openssl x509 -in "$cert" -noout -checkend $((1824 * 86400))
openssl verify -CAfile "$cert" -verify_hostname mailpit.mailpit.svc.cluster.local "$cert"
cmp <(openssl x509 -in "$cert" -pubkey -noout) <(openssl pkey -in "$key" -pubout)
renewed=$(sha256sum "$cert" "$key")
prepare_smtp "$root"
test "$accounts" = "$(sha256sum "$root"/smtp/{users,keycloak,grouper})"
test "$renewed" = "$(sha256sum "$cert" "$key")"
