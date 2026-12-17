#!/usr/bin/env bash
# Run from any directory. Keep full build and bootstrap output private.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../../.."
case ${1:-gateway-tests} in
all | gateway-tests) target=${1:-gateway-tests} ;;
*)
  echo "Usage: $0 [gateway-tests|all]" >&2
  exit 2
  ;;
esac
if (($# > 1)); then
  echo 'Choose one target.' >&2
  exit 2
fi
umask 077
mkdir -p local/codex-cloud
log=$(mktemp "$PWD/local/codex-cloud/verify.XXXXXXXX")
echo "Log: $log"
cloud() { bash scripts/codex-cloud.sh "$@"; }
step() {
  printf '[%s] %s\n' "$(date -u +%T)" "$*" | tee -a "$log"
  cloud "$@" >>"$log" 2>&1 || {
    status=$?
    echo "Stopped at $* (exit $status). Inspect $log" >&2
    exit "$status"
  }
}

features=$(curl -V | grep '^Features:' || true)
for feature in HTTP2 HTTP3; do
  if ! grep -qw "$feature" <<<"$features"; then
    echo "curl needs $feature for the Cloud listener test" >&2
    exit 1
  fi
done
export BUILDKIT_PROGRESS=plain
step prepare
grep -E '^(engine=|inner storage=|inner volumes=)' "$log"
required=(toolbox kcp gateway extension httpbun ad postgres mail keycloak mock-idp
  headlamp aspire valkey rls mock-metrics)
if [[ $target == all ]]; then
  required+=(grouper-web grouper-worker scim scim-ui relay backstage)
fi
step up "$target"
step test
cloud compose ps -a --format json | python3 -c '
import json, sys
expected = set(sys.argv[1:])
ready = set()
for line in sys.stdin:
    row = json.loads(line)
    if row["State"] == "running" and row.get("Health") in ("", None, "healthy"):
        ready.add(row["Service"])
if expected - ready:
    sys.exit("Not ready: " + ", ".join(sorted(expected - ready)))
print(f"Ready: {len(expected)} required services")
' "${required[@]}"
grep -E '^HTTP/[23] 200$|^GatewayErrorPolicy:' "$log"
echo "Verified: $target"
