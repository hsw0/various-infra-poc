#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
fixture=$(mktemp -d)
trap 'rm -rf "$fixture"' EXIT
mkdir "$fixture/bin"
cp start.sh init-local.sh stop.sh "$fixture/"
mkdir -p "$fixture/ad/mounts"
touch "$fixture/ad/mounts/service-access.sh"

cat <<'ENGINE' >"$fixture/bin/engine"
#!/bin/sh
printf '%s\n' "$*" >>"$calls"
case "$*" in
  'compose up -d --build --wait --wait-timeout 240 toolbox')
    exit "${init_status:-0}"
    ;;
  'compose exec -T --user 10001:10001 toolbox kubectl config view --raw --minify')
    printf 'fixture-kubeconfig\n'
    ;;
  'compose run --rm --no-deps -T -e KUBECONFIG=/dev/stdin --entrypoint envoy-gateway gateway certgen --disable-topology-injector')
    grep -qx fixture-kubeconfig || exit 46
    exit "${certgen_status:-0}"
    ;;
  'compose exec -T toolbox poc-runtime env')
    printf 'POSTGRES_PASSWORD=fixture-password\n'
    ;;
  'compose up -d --wait --wait-timeout 240 gateway httpbun'*)
    test "$POC_POSTGRES_PASSWORD" = fixture-password
    ;;
esac
ENGINE
chmod +x "$fixture/bin/engine"
export CONTAINER_ENGINE="$fixture/bin/engine"
export calls="$fixture/calls"

export init_status=42
status=0
"$fixture/start.sh" >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 42
grep -Fx 'Startup stopped at [init] (exit 42)' "$fixture/err"
if grep -q 'Ready:' "$fixture/out" "$fixture/err"; then exit 1; fi

export init_status=0
status=0
certgen_status=47 "$fixture/start.sh" >"$fixture/out" 2>"$fixture/err" || status=$?
test "$status" = 47
if grep -q 'bootstrap/certs.sh' "$calls"; then exit 1; fi

export kc_status=43
: >"$calls"
"$fixture/start.sh" all >"$fixture/out" 2>"$fixture/err"
test "$(find "$fixture/.local" -type f | wc -l | tr -d ' ')" = 2
grep -Fx 'Ready: all' "$fixture/err"
grep -q 'python -m bootstrap$' "$calls"

run_group() {
  : >"$calls"
  "$fixture/start.sh" "$@" >"$fixture/out" 2>"$fixture/err"
}
run_group toolbox
test "$(wc -l <"$calls")" -eq 1
run_group
test "$(grep -cx 'compose build gateway' "$calls")" = 1
grep -q 'toolbox sh /poc/bootstrap/certs.sh$' "$calls"
grep -q 'gateway httpbun$' "$calls"
if grep -Ev 'poc-runtime' "$calls" | grep -Eq 'valkey|rls|keycloak|postgres|backstage'; then exit 1; fi
run_group limits
grep -q 'mock-metrics rls$' "$calls"
if grep -Eq 'postgres|mock-idp|backstage' "$calls"; then exit 1; fi
run_group gateway-tests
grep -q 'headlamp aspire$' "$calls"
grep -q 'mock-metrics rls$' "$calls"
if grep -Eq 'seed.gsh|backstage' "$calls"; then exit 1; fi
"$fixture/stop.sh" limits
test "$(tail -1 "$calls")" = 'compose stop rls mock-metrics valkey'
