#!/usr/bin/env bash
set -euo pipefail

unset DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH BUILDX_BUILDER
cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
state="$PWD/local/codex-cloud"
checkout_id=$(printf '%s' "$PWD" | sha256sum | cut -c1-12)
node="envoygateway-cloud-$checkout_id-k3s"
volume="$node-data-v5"
assets="$state/k3s"
image=docker.io/library/docker:29.10.2-dind-rootless@sha256:e56c5ebc87cf108b571f65b11955793eeeda593c7ef40565e368a222c28f9ad9
export CONTAINER_ENGINE="$PWD/scripts/k8s/engine.py"
outer() { docker --host=unix:///var/run/docker.sock "$@"; }
kube() { outer exec -i "$node" k3s kubectl "$@"; }
toolbox() { kube -n toolbox exec -i deployment/toolbox -- "$@"; }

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
        mv -T -- "$staging" "$root" || [[ -d $root ]]
    fi
    printf '%s\n' "$root"
)

run_cloud_container() {
    local name=$1 address
    local proxy_args=()
    shift
    if [[ ${HTTPS_PROXY:-} == http://proxy:* || ${HTTP_PROXY:-} == http://proxy:* ]]; then
        address=$(getent ahostsv4 proxy | awk 'NR == 1 { ip=$1 } END { print ip }')
        [[ -n $address ]]
        proxy_args+=(--add-host "proxy:$address")
    fi
    outer run -d --name "$name" --privileged --device=/dev/fuse \
        --user 0:0 --entrypoint /bin/sh "${proxy_args[@]}" \
        -e HTTP_PROXY -e HTTPS_PROXY -e NO_PROXY -e http_proxy -e https_proxy -e no_proxy "$@"
}

read_config() {
    if [[ ! -r "$state/config-root" ]]; then
        echo 'Run bash scripts/codex-cloud.sh up first.' >&2
        return 1
    fi
    read -r POC_CONFIG_ROOT <"$state/config-root"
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

download() {
    local file="$assets/$1" checksum=$2 url=$3
    if ! printf '%s  %s\n' "$checksum" "$file" | sha256sum --status -c - 2>/dev/null; then
        curl --proto '=https' --proto-redir '=https' -fsSL --retry 3 -o "$file.part" "$url"
        printf '%s  %s\n' "$checksum" "$file.part" | sha256sum -c -
        chmod 755 "$file.part"
        mv "$file.part" "$file"
    fi
}

start_node() {
    local retries restarted=false
    if outer container inspect "$node" >/dev/null 2>&1; then
        if [[ $(outer inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/poc"}}{{.Name}}{{end}}{{end}}' "$node") != "$volume" ]]; then
            echo "Stop the previous node with ./poc down before starting the new volume." >&2
            exit 1
        fi
    else
        install -d -m 755 "$assets"
        download k3s ad6b0a993104a25431e33689048daa021c446e0dbe084da22ab3efe4cea65107 \
            https://github.com/k3s-io/k3s/releases/download/v1.37.4%2Bk3s1/k3s
        download crun 5774caf8c8829ddd80581b8cb43b49ead741bc07d647c80b857d66674764bae7 \
            https://github.com/containers/crun/releases/download/1.32/crun-1.32-linux-amd64
        install -m 755 scripts/k3s/{node,crun}.sh scripts/k8s/issuer.sh "$assets"
        install -m 644 scripts/k3s/containerd.toml "$assets"
        run_cloud_container "$node" \
            -p 127.0.0.1:8443:30443/tcp -p 127.0.0.1:8443:30443/udp \
            -p 127.0.0.1:19000:31000 -p 127.0.0.1:19001:31001 \
            -e K3S_DATA_DIR=/var/lib/poc/k3s \
            --mount "type=volume,src=$volume,dst=/var/lib/poc" \
            --mount "type=bind,src=$assets,dst=/opt/poc,readonly" \
            --mount "type=bind,src=$assets/k3s,dst=/usr/local/bin/k3s,readonly" \
            --mount "type=bind,src=$assets/containerd.toml,dst=/var/lib/poc/k3s/agent/etc/containerd/config-v3.toml.d/poc.toml,readonly" \
            --mount "type=bind,src=${CODEX_BUILD_CA:-/etc/ssl/certs/ca-certificates.crt},dst=/etc/ssl/certs/ca-certificates.crt,readonly" \
            "$image" /opt/poc/node.sh
    fi
    for ((retries=0; retries<90; retries++)); do
        if kube -n kube-system get node/poc deployment/coredns --request-timeout=3s >/dev/null 2>&1; then
            kube wait --for=condition=Ready node/poc --timeout=90s
            kube -n kube-system rollout status deployment/coredns --timeout=180s
            kube wait --for=create storageclass/local-path --timeout=90s
            kube -n kube-system rollout status deployment/local-path-provisioner --timeout=180s
            outer exec "$node" k3s ctr plugins ls | grep -E 'snapshotter.*fuse-overlayfs.*ok'
            return
        fi
        if [[ $(outer inspect -f '{{.State.Running}}' "$node") != true ]]; then
            # Recreating a container with an existing datastore can change the node IP.
            # kube-proxy exits once after k3s has persisted the new address.
            if ! $restarted && outer logs --tail=100 "$node" 2>&1 | grep -F 'NodeIPs changed for the node' >/dev/null; then
                restarted=true
                outer start "$node"
            else
                break
            fi
        fi
        sleep 1
    done
    echo "Check the k3s container logs locally for $node. Use k3s down before retrying a stopped node." >&2
    return 1
}

install_builder() {
    local archive=buildkit-v0.35.2.linux-amd64.tar.gz
    local checksums=(
        "cec14d8e690e209fe6f3c7187b1e9e0a6baef67b77883a75815a44ea0c55c165  $assets/buildctl"
        "797425a1756096baf3b443b7f20d955a81c32baa9dec6d044f1dd6ff41147732  $assets/buildkitd"
    )
    if ! printf '%s\n' "${checksums[@]}" | sha256sum --status -c - 2>/dev/null; then
        download "$archive" 4c4f173e211d644cc02b04f6af5701d570888edcc28509e2b2835fa1cff49b67 \
            "https://github.com/moby/buildkit/releases/download/v0.35.2/$archive"
        tar -xzf "$assets/$archive" --strip-components=1 -C "$assets" bin/buildctl bin/buildkitd
        chmod 755 "$assets"/build{ctl,kitd}
        printf '%s\n' "${checksums[@]}" | sha256sum -c -
        rm -f -- "$assets/$archive"
    fi
    install -m 644 scripts/k3s/buildkitd.toml "$assets"
}

stop_builder() {
    outer exec "$node" sh -ec '
        pid=$(cat /run/poc-buildkit.pid)
        if [ "$(cat "/proc/$pid/comm" 2>/dev/null)" = buildkitd ]; then
            kill -TERM "$pid"
        fi'
}

build_images() (
    install_builder
    # buildctl invokes the Docker CLI as a transport. Keep it on the verified socket.
    export DOCKER_HOST=unix:///var/run/docker.sock
    # The server and its socket stay on the node. The host client connects over docker exec.
    outer exec -d "$node" sh -ec '
        umask 022
        ln -sfn /opt/poc/buildctl /usr/local/bin/buildctl
        echo $$ > /run/poc-buildkit.pid
        exec /opt/poc/buildkitd --config /opt/poc/buildkitd.toml --root /var/lib/poc/buildkit >/tmp/buildkit.log 2>&1'
    trap stop_builder EXIT
    for _ in {1..30}; do
        if outer exec "$node" /opt/poc/buildctl debug workers 2>/dev/null | grep linux/amd64 >/dev/null; then
            python3 -m scripts.k3s.build "$node" "$1"
            return
        fi
        sleep 1
    done
    echo "BuildKit did not start. Check /tmp/buildkit.log in $node." >&2
    exit 1
)

if [[ ${1:-} == k3s ]]; then shift; fi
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
                toolbox|core|ad|sso|limits|dashboards|gateway-tests|grouper|backstage|all) ;;
                eg-extension|mock-metrics|rls|relay|grouper-worker|keycloak|backstage:check|backstage:config-check)
                    [[ $1 == build ]] || { echo "Unknown workload group: $target" >&2; exit 2; } ;;
                *) echo "Unknown workload group or build target: $target" >&2; exit 2 ;;
            esac
        else
            case $target in
                gateway-api-crds|envoy-gateway-crds|envoy-gateway|cert-manager-crds|cert-manager|external-secrets-crds|external-secrets|headlamp|valkey) ;;
                *) echo "Usage: ./poc install {gateway-api-crds|envoy-gateway-crds|envoy-gateway|cert-manager-crds|cert-manager|external-secrets-crds|external-secrets|headlamp|valkey}" >&2; exit 2 ;;
            esac
        fi
        (( $# <= 2 )) || exit 2
        if [[ $(id -u) != 1000 || $(uname -m) != x86_64 || ! -c /dev/fuse ]] ||
            ! outer info --format '{{json .SecurityOptions}}' | grep '"name=rootless"' >/dev/null; then
            echo 'This lab requires x86_64, UID 1000, /dev/fuse and rootless Docker.' >&2
            exit 1
        fi
        mkdir -p "$state"
        exec 8<"$state"
        flock -n 8 || { echo 'A lab operation is already running.' >&2; exit 1; }
        echo '[node] Start k3s'
        start_node
        if [[ $1 == install ]]; then
            exec "$CONTAINER_ENGINE" install "$target"
        fi
        POC_CONFIG_ROOT=$(prepare_config)
        export POC_CONFIG_ROOT
        if [[ $1 == build || ( $POC_IMAGES == local && ${POC_PREBUILT:-0} != 1 ) ]]; then
            build_images "$target"
        fi
        if [[ $1 == build ]]; then exit 0; fi
        "$CONTAINER_ENGINE" prepare "$target"
        printf '%s\n' "$POC_CONFIG_ROOT" >"$state/config-root"
        ./start.sh "$target"
        if [[ $target != toolbox ]]; then
            toolbox poc-runtime gateway-ca >"$state/ca.pem"
        fi
        "$CONTAINER_ENGINE" verify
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
    storage)
        echo "Node: $node   Volume: $volume"
        kube get pvc -A -l app.kubernetes.io/part-of=infra-poc
        echo "Host binaries and configuration (KiB)"
        du -sk local/codex-cloud/k3s
        outer exec "$node" sh -ec '
            cd /var/lib/poc
            df -h .
            echo "Node volume (KiB, . is the total)"
            du -xkd1 . | sort -nr
            if [ -d storage ]; then
                echo "Local PVC usage (KiB, included in ./storage)"
                du -xkd1 storage | sort -nr
            fi
            echo "Containerd detail (KiB, included in ./k3s)"
            du -xkd1 k3s/agent/containerd | sort -nr | head -8
            k3s crictl images'
        ;;
    helm) shift; exec "$CONTAINER_ENGINE" helm "$@" ;;
    kubectl) shift; kube "$@" ;;
    exec) shift; exec "$CONTAINER_ENGINE" exec "$@" ;;
    run) read_config; shift; exec -- "$@" ;;
    stop) shift; exec ./stop.sh "$@" ;;
    down)
        if outer container inspect "$node" >/dev/null 2>&1; then
            exec 8<"$state"
            flock -n 8 || { echo 'A lab operation is already running.' >&2; exit 1; }
            if [[ $(outer inspect -f '{{.State.Running}}' "$node") == true ]]; then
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
                outer stop -t 30 "$node"
            fi
            outer rm -v "$node"
        fi
        ;;
    *)
        echo "Usage: $0 [k3s] {images RUN_ID|install COMPONENT|up [group]|build [group|image]|test|storage|helm ...|kubectl ...|exec ...|run ...|stop ...|down}" >&2
        exit 2
        ;;
esac
