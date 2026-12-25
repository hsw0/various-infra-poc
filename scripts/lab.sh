#!/usr/bin/env bash
# The provider supplies the node lifecycle and kubectl transport.
: "${state:?}" "${node:?}"
export CONTAINER_ENGINE="$PWD/scripts/k8s/engine.py"
toolbox() { kube -n toolbox exec -i deployment/toolbox -- "$@"; }

with_lab_lock() {
    mkdir -p "$state"
    exec 8>>"$state/.lock"
    lock_fd 8 'A lab operation is already running.'
    # Keep the lock in this shell. Podman helpers can outlive the CLI that started them.
    "$@" 8>&-
}

start_lab() {
    local target=$2
    echo "[node] Start $node"
    start_node
    if [[ $1 == install && $target == flux ]]; then
        command -v git >/dev/null || { echo 'Install Git to publish the local Flux source.' >&2; return 1; }
        python3 -m scripts.k8s.flux
        return
    fi
    if [[ $1 == install ]]; then
        "$CONTAINER_ENGINE" install --standalone "$target"
        return
    fi
    POC_CONFIG_ROOT=$(prepare_config)
    export POC_CONFIG_ROOT
    if [[ $1 == build || ( $POC_IMAGES == local && ${POC_PREBUILT:-0} != 1 ) ]]; then
        build_images "$target"
    fi
    if [[ $1 == build ]]; then return; fi
    "$CONTAINER_ENGINE" prepare "$target"
    printf '%s\n' "$POC_CONFIG_ROOT" >"$state/config-root"
    ./start.sh "$target"
    if [[ $target != toolbox ]]; then
        toolbox poc-runtime gateway-ca >"$state/ca.pem"
    fi
    "$CONTAINER_ENGINE" verify
}

stop_workloads() {
    # Leave the CA and PVCs in place. On the next boot, start.sh brings up
    # the database and identity services before Grouper and Backstage.
    if [[ -n $(kube get ns poc-gateway --ignore-not-found -o name) ]]; then
        kube delete apiservice -l app.kubernetes.io/part-of=infra-poc --ignore-not-found
        "$CONTAINER_ENGINE" uninstall-charts
        kube delete deployments,statefulsets -A -l app.kubernetes.io/part-of=infra-poc --timeout=120s
        kube -n envoygateway-system wait --for=delete pods -l control-plane=envoy-gateway --timeout=120s
        kube -n envoygateway-system delete deployment rls --ignore-not-found --timeout=120s
        kube -n envoygateway-system wait --for=delete pods -l app.kubernetes.io/name=envoy-ratelimit --timeout=120s
        kube -n poc-gateway delete deployment envoy --ignore-not-found --timeout=120s
        kube -n poc-gateway wait --for=delete pods -l gateway.networking.k8s.io/gateway-name=example --timeout=120s
        kube -n mock-metrics delete pods -l app.kubernetes.io/name=shedding-origin --timeout=120s
        kube wait --for=delete pods -A -l app.kubernetes.io/part-of=infra-poc --timeout=120s
    fi
}

prepare_config() (
    mkdir -p "$state/configs"
    archive=$(mktemp "$state/configs/.archive.XXXXXXXX")
    staging=
    trap 'rm -f -- "$archive"; if [[ -n $staging ]]; then rm -rf -- "$staging"; fi' EXIT
    bash scripts/export-config.sh >"$archive"
    key=$(sha256sum "$archive" | cut -c1-24)
    root="$state/configs/$key"
    if [[ ! -d $root ]]; then
        staging=$(mktemp -d "$state/configs/.config.XXXXXXXX")
        tar -xf "$archive" -C "$staging"
        chmod -R a+rX "$staging"
        mv "$staging" "$root"
    fi
    printf '%s\n' "$root"
)

read_config() {
    if [[ ! -r "$state/config-root" ]]; then
        echo 'Run ./start.sh first.' >&2
        return 1
    fi
    read -r POC_CONFIG_ROOT <"$state/config-root"
    case $POC_CONFIG_ROOT in
        "$PWD/local/$POC_PROVIDER/configs/"*)
            POC_CONFIG_ROOT="$state/configs/${POC_CONFIG_ROOT##*/}"
            ;;
    esac
    export POC_CONFIG_ROOT
}

test_listeners() {
    local protocol result
    for protocol in 2:--http2 3:--http3-only; do
        result=$(curl "${protocol#*:}" --noproxy '*' --cacert "$state/ca.pem" --max-time 15 \
            --resolve httpbun.poc.localhost:8443:127.0.0.1 -fsS -o /dev/null \
            -w '%{http_version} %{http_code}' https://httpbun.poc.localhost:8443/get)
        printf 'HTTP/%s\n' "$result"
        [[ $result == "${protocol%%:*} 200" ]]
    done
}

case ${1:-} in
    images)
        if [[ ! ${2:-} =~ ^[0-9]+$ || ( $# != 2 && ( $# != 4 || ${3:-} != --archive ) ) ]]; then
            echo "Usage: ./poc images ACTIONS_RUN_ID [--archive k8s-images.zip]" >&2
            exit 2
        fi
        # Check the complete artifact and build inputs before replacing the local lock.
        mkdir -p "$state"
        staging=$(mktemp -d "$state/images.XXXXXXXX")
        trap 'rm -rf -- "$staging"' EXIT
        revision=$(gh api "repos/{owner}/{repo}/actions/runs/$2" --jq '
            select(.path == ".github/workflows/build-image.yml" and .conclusion == "success") | .head_sha')
        if [[ ! $revision =~ ^[0-9a-f]{40}$ ]]; then
            echo "Expected a successful build-image.yml run." >&2
            exit 1
        fi
        if [[ $# == 4 ]]; then
            # A downloaded artifact also works where the CLI cannot follow GitHub's storage redirect.
            checksum=$(gh api "repos/{owner}/{repo}/actions/runs/$2/artifacts?name=k8s-images" \
                --jq '.artifacts[] | select(.name == "k8s-images") | .digest')
            python3 - "$4" "$checksum" "$staging/images.lock.json" <<'PY'
import hashlib, io, sys, zipfile
from pathlib import Path

archive = Path(sys.argv[1]).read_bytes()
if "sha256:" + hashlib.sha256(archive).hexdigest() != sys.argv[2]:
    sys.exit("GitHub artifact checksum mismatch")
with zipfile.ZipFile(io.BytesIO(archive)) as z:
    Path(sys.argv[3]).write_bytes(z.read("images.lock.json"))
PY
        elif ! gh run download "$2" --name k8s-images --dir "$staging" 2>"$staging/download.log"; then
            # The CLI can include signed redirect URLs in its error messages.
            echo "Download failed. Check the run for k8s-images and retry with --archive k8s-images.zip." >&2
            exit 1
        fi
        jq -e --arg revision "$revision" '.revision == $revision' "$staging/images.lock.json" >/dev/null
        python3 -m scripts.k8s.images check "$staging/images.lock.json"
        mv "$staging/images.lock.json" k8s/images.lock.json
        ;;
    up|build|install)
        target=${2:-core}
        if [[ $1 != install ]]; then
            if [[ $1 == build || ${POC_PREBUILT:-0} == 1 ]]; then
                POC_IMAGES=local
            fi
            export POC_IMAGES=${POC_IMAGES:-registry}
            case $POC_IMAGES in
                registry)
                    if [[ ! -s k8s/images.lock.json ]]; then
                        echo 'Missing k8s/images.lock.json. Run ./poc images ACTIONS_RUN_ID or set POC_IMAGES=local.' >&2
                        exit 1
                    fi ;;
                local) ;;
                *) echo "Use POC_IMAGES=registry or POC_IMAGES=local" >&2; exit 2 ;;
            esac
            case $target in
                toolbox|core|ad|sso|limits|dashboards|gateway-tests|grouper|backstage|vaultwarden|openbao|rabbitmq|knative|all) ;;
                eg-extension|mock-metrics|rls|relay|grouper-worker|keycloak|backstage:check|backstage:config-check)
                    [[ $1 == build ]] || { echo "Unknown workload group: $target" >&2; exit 2; } ;;
                *) echo "Unknown workload group or build target: $target" >&2; exit 2 ;;
            esac
        else
            case $target in
                flux|gateway-api-crds|envoy-gateway-crds|envoy-gateway|cert-manager-crds|cert-manager|external-secrets-crds|external-secrets|headlamp|valkey) ;;
                *) echo "Usage: ./poc install {flux|gateway-api-crds|envoy-gateway-crds|envoy-gateway|cert-manager-crds|cert-manager|external-secrets-crds|external-secrets|headlamp|valkey}" >&2; exit 2 ;;
            esac
        fi
        (( $# <= 2 )) || exit 2
        require_runtime
        with_lab_lock start_lab "$1" "$target"
        ;;
    test)
        read_config
        # Toolbox reads the snapshot. The tests Pod reads its mounted ConfigMap.
        test_checksums=$(cd "$POC_CONFIG_ROOT" && sha256sum tests/*.py)
        if ! sha256sum --check --quiet <<<"$test_checksums" ||
            ! kube -n tests exec -i deployment/tests -- sha256sum --check --quiet <<<"$test_checksums"; then
            echo 'Test sources differ. Run ./poc up gateway-tests or ./poc up all before ./poc test.' >&2
            exit 1
        fi
        sh test/valkey-acl.sh
        toolbox poc-runtime gateway-ca >"$state/ca.pem"
        test_listeners
        kube -n tests exec deployment/tests -- python -m tests.verify
        kube -n envoygateway-system create token cpu-reader --duration=10m |
            kube -n tests exec -i deployment/tests -- python -m tests.verify_metrics
        kube -n tests exec deployment/tests -- python -m tests.verify_workload
        kube -n tests exec deployment/tests -- python -m tests.verify_login
        toolbox /poc/.venv/bin/python - <"$POC_CONFIG_ROOT/tests/verify_oidc.py"
        toolbox /poc/.venv/bin/python - <"$POC_CONFIG_ROOT/tests/verify_reload.py"
        "$CONTAINER_ENGINE" verify
        ;;
    storage) storage ;;
    helm) shift; exec "$CONTAINER_ENGINE" helm "$@" ;;
    kubectl) shift; kube "$@" ;;
    exec) shift; exec "$CONTAINER_ENGINE" exec "$@" ;;
    run) read_config; shift; exec -- "$@" ;;
    stop) shift; exec ./stop.sh "$@" ;;
    down) with_lab_lock down ;;
    *)
        echo "Usage: ./poc {images RUN_ID|install COMPONENT|up [group]|build [group|image]|test|storage|helm ...|kubectl ...|exec ...|run ...|stop ...|down}" >&2
        exit 2
        ;;
esac
