#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
"${CONTAINER_ENGINE:-./scripts/k8s/engine.py}" exec -T toolbox sh -eu <<'SH'
kv() {
  if [ "$1" = --user ]; then
    user=$2
    shift 2
    poc-runtime "valkey-$user" --raw -e "$@"
  else
    valkey-cli --raw -e --tls --cacert /run/configmaps/trust/gateway.pem -h valkey.poc-gateway.svc.cluster.local "$@"
  fi
}
denied() {
  if output=$(kv "$@" 2>&1) || ! printf '%s' "$output" | grep -q NOPERM; then
    echo "Expected NOPERM for $*" >&2
    exit 1
  fi
}
if output=$(kv PING 2>&1) || ! printf '%s' "$output" | grep -q NOAUTH; then
  echo "Expected NOAUTH for an anonymous PING" >&2
  exit 1
fi
test "$(kv --user default PING)" = PONG
denied --user default GET poc:rls:probe
denied --user default SET poc:quota:probe 1 EX 1
denied --user default CONFIG GET maxmemory
denied --user default ACL WHOAMI
denied --user default CLIENT PAUSE 1
test "$(poc-runtime valkey-admin --raw ACL WHOAMI)" = admin
test "$(poc-runtime valkey-admin --raw CONFIG GET maxmemory-policy | tail -1)" = noeviction
test "$(kv --user admin ACL DRYRUN fault CLIENT PAUSE 1)" = OK
denied --user fault GET poc:rls:probe
denied --user fault CONFIG GET maxmemory

kv --user rls GET poc:rls:probe >/dev/null
denied --user rls INCRBY poc:quota:probe 0
denied --user rls SET poc:rls:probe 1 EX 1
denied --user rls CLIENT PAUSE 1

kv --user quota GET poc:quota:probe >/dev/null
denied --user quota GET poc:rls:probe
denied --user quota EVAL 'return redis.call("GET", KEYS[1])' 1 poc:rls:probe
denied --user quota CLIENT PAUSE 1
echo "Valkey ACL checks passed"
SH
