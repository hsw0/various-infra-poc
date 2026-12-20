#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
"${CONTAINER_ENGINE:-./scripts/k8s/engine.py}" exec -T toolbox sh -eu <<'SH'
kv() {
  valkey-cli --raw -e -h valkey.poc-gateway.svc.cluster.local "$@"
}
denied() {
  if output=$(kv "$@" 2>&1) || ! printf '%s' "$output" | grep -q NOPERM; then
    echo "Expected NOPERM for $*" >&2
    exit 1
  fi
}
test "$(kv PING)" = PONG
denied GET poc:rls:probe
denied SET poc:quota:probe 1 EX 1
denied CONFIG GET maxmemory
denied ACL WHOAMI
denied CLIENT PAUSE 1
test "$(poc-runtime valkey-admin --raw ACL WHOAMI)" = admin
test "$(poc-runtime valkey-admin --raw CONFIG GET maxmemory-policy | tail -1)" = noeviction

auth=$(cat /run/secrets/redis-auth)
export VALKEYCLI_AUTH="${auth#rls:}"
kv --user rls GET poc:rls:probe >/dev/null
denied --user rls INCRBY poc:quota:probe 0
denied --user rls SET poc:rls:probe 1 EX 1
denied --user rls CLIENT PAUSE 1

VALKEYCLI_AUTH=$(cat /run/secrets/quota)
kv --user quota GET poc:quota:probe >/dev/null
denied --user quota GET poc:rls:probe
denied --user quota EVAL 'return redis.call("GET", KEYS[1])' 1 poc:rls:probe
denied --user quota CLIENT PAUSE 1
echo "Valkey ACL checks passed"
SH
