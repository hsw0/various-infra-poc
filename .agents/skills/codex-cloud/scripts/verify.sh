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
mkdir -p .local/codex-cloud
log=$(mktemp "$PWD/.local/codex-cloud/verify.XXXXXXXX")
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
    echo "curl needs $feature for the Codex Cloud listener test" >&2
    exit 1
  fi
done
step up "$target"
step test
grep -E '^HTTP/[23] 200$|^GatewayErrorPolicy:|^Ready: [0-9]+ required workloads' "$log"
echo "Verified: $target"
