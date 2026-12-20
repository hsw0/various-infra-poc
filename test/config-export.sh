#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

fixture=$(mktemp -d)
trap 'rm -rf "$fixture"' EXIT
mkdir "$fixture/full" "$fixture/tests-only" "$fixture/roundtrip"
bash scripts/export-config.sh "$fixture/full"
bash scripts/export-config.sh --tests "$fixture/tests-only"
test -x "$fixture/full/bootstrap/bin/poc-init"
test -x "$fixture/full/bootstrap/bin/poc-runtime"
diff -r "$fixture/full/tests" "$fixture/tests-only/tests"
test "$(ls -A "$fixture/tests-only")" = tests

engine=${CONTAINER_ENGINE:-docker}
POC_CONFIG_ROOT="$fixture/full" POC_TEST_ROOT="$fixture/tests-only" \
  "$engine" compose -f compose.yaml --profile test config --format json |
  python3 -c '
import json
from pathlib import Path
import sys

config, tests = (Path(path).resolve() for path in sys.argv[1:])
for name, service in json.load(sys.stdin)["services"].items():
    for mount in service.get("volumes", []):
        if mount["type"] != "bind":
            continue
        source = Path(mount["source"])
        if name == "tests":
            assert source == tests / "tests", source
        else:
            assert config in source.parents, source
        assert source.exists(), source
' "$fixture/full" "$fixture/tests-only"

mkdir "$fixture/full/scripts" "$fixture/full/.local"
cp scripts/export-config.sh "$fixture/full/scripts/"
printf 'local scratch\n' >"$fixture/full/.local/samba-admin"
printf 'private scratch\n' >"$fixture/full/ad/mounts/private.key"
bash "$fixture/full/scripts/export-config.sh" "$fixture/roundtrip"
test ! -e "$fixture/roundtrip/.local"
test ! -e "$fixture/roundtrip/ad/mounts/private.key"

(
  cp scripts/codex-cloud.sh "$fixture/full/scripts/"
  cd "$fixture/full"
  mkdir -p local/codex-cloud test
  printf 'test "$CONTAINER_ENGINE" = docker && test -n "$DOCKER_HOST"\n' >test/valkey-acl.sh
  export saved_config="$fixture/roundtrip"
  printf '%s\n' "$saved_config" >local/codex-cloud/config-root
  DOCKER_CONTEXT=outer CONTAINER_ENGINE=podman bash scripts/codex-cloud.sh run bash -euc '
    test -z "${DOCKER_CONTEXT:-}"
    test "$CONTAINER_ENGINE" = docker
    test "$DOCKER_HOST" = "unix://$PWD/local/codex-cloud/socket/docker.sock"
    test "$COMPOSE_FILE" = compose.yaml:compose.build-ca.yaml:compose.cloud.yaml
    test "$POC_CONFIG_ROOT" = "$saved_config"
    test "$1" = "one argument"
  ' check "one argument"
  if bash scripts/codex-cloud.sh run bash -c 'exit 42'; then exit 1; else test "$?" = 42; fi
  for test_source in verify verify_kcp_oidc verify_reload; do
    printf '\n# Test source changed after startup.\n' >>"tests/$test_source.py"
  done
  printf 'old-project\n' >local/codex-cloud/ca.pem

  # The child Bash process running codex-cloud.sh calls this exported function.
  # shellcheck disable=SC2329
  docker() {
    test "$POC_CONFIG_ROOT" = "$saved_config"
    test ! -e "$POC_TEST_ROOT/gateway"
    case $3 in
      cp)
        test "$4" = gateway:/resources/ca.pem
        printf 'current-project\n' >"$5" ;;
      run) cmp tests/verify.py "$POC_TEST_ROOT/tests/verify.py" ;;
      exec) grep -Fqx '# Test source changed after startup.' ;;
      *) return 1 ;;
    esac
  }
  curl() {
    grep -qx current-project local/codex-cloud/ca.pem || return 1
    case $1 in
      --http2) printf '2 200\n' ;;
      --http3-only) printf '3 200\n' ;;
      *) return 1 ;;
    esac
  }
  export -f docker curl
  bash scripts/codex-cloud.sh test
  test "$(<local/codex-cloud/config-root)" = "$saved_config"
)

mv "$fixture/full/ad/mounts/staff.psv" "$fixture/full/ad/mounts/staff.original.psv"
ln -s ../../.local/samba-admin "$fixture/full/ad/mounts/staff.psv"
if bash "$fixture/full/scripts/export-config.sh" >"$fixture/blocked.tar" 2>"$fixture/blocked.log"; then
  printf 'Export followed a symlink in place of an allowlisted file.\n' >&2
  exit 1
fi
test ! -s "$fixture/blocked.tar"
grep -Fx 'Expected a regular file: ad/mounts/staff.psv' "$fixture/blocked.log"
printf 'Verified public config export and separate test mounts.\n'
