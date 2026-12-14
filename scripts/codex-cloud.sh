#!/usr/bin/env bash
set -euo pipefail

unset DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH COMPOSE_FILE
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
state="$PWD/local/codex-cloud"
checkout_id=$(printf '%s' "$PWD" | sha256sum | cut -c1-12)
container="envoygateway-cloud-$checkout_id"
volume=${CODEX_CLOUD_DATA_VOLUME:-$container-data}
image=docker:29.10.2-dind-rootless
socket="unix://$state/socket/docker.sock"

outer() { docker --host=unix:///var/run/docker.sock "$@"; }
inner() { docker --host="$socket" "$@"; }
export COMPOSE_FILE=compose.yaml:compose.build-ca.yaml:compose.cloud.yaml
dc() { inner compose "$@"; }

prepare_config() {
    mkdir -p "$state/configs"
    local archive key
    archive=$(mktemp "$state/configs/.archive.XXXXXXXX")
    tar -cf "$archive" bootstrap/*.py bootstrap/*.sh config/kcp config/resource \
        gateway/config.yaml config/errors.lua mock-idp tests/*.py valkey/valkey.conf \
        bootstrap/bin/poc-init bootstrap/bin/poc-runtime ad grouper/mounts grouper/templates mail keycloak/mounts postgres \
        backstage/mounts
    key=$(sha256sum "$archive" | cut -c1-24)
    POC_CONFIG_ROOT="$state/configs/$key"
    if [[ ! -d $POC_CONFIG_ROOT ]]; then
        local staging
        staging=$(mktemp -d "$state/configs/.config.XXXXXXXX")
        tar -xf "$archive" -C "$staging"
        chmod -R a+rX "$staging"
        mv -T -- "$staging" "$POC_CONFIG_ROOT"
    fi
    rm -- "$archive"
    export POC_CONFIG_ROOT
}

start_engine() {
    if [[ $(id -u) != 1000 || $(uname -m) != x86_64 || ! -c /dev/fuse ]]; then
        echo 'This launcher requires Codex Cloud x86_64, UID 1000, and /dev/fuse.' >&2
        return 1
    fi
    if [[ $(outer inspect -f '{{.State.Running}}' "$container" 2>/dev/null || true) != true ]]; then
        if outer container inspect "$container" >/dev/null 2>&1; then
            outer rm -v "$container"
        fi
        mkdir -p "$state/engine" "$state/socket"
        chmod 700 "$state/socket"
        install -m 755 scripts/codex-cloud-init.sh "$state/engine/init.sh"
        if [[ -n ${CODEX_PROXY_CERT:-} ]]; then
            install -m 644 "$CODEX_PROXY_CERT" "$state/engine/proxy-ca.crt"
        else
            rm -f -- "$state/engine/proxy-ca.crt"
        fi
        local proxy_args=()
        if [[ ${HTTPS_PROXY:-} == http://proxy:* || ${HTTP_PROXY:-} == http://proxy:* ]]; then
            local address
            address=$(getent ahostsv4 proxy | awk 'NR == 1 { ip=$1 } END { print ip }')
            [[ -n $address ]]
            proxy_args+=(--add-host "proxy:$address")
        fi
        rm -f -- "$state/socket/docker.sock"
        outer pull "$image"
        outer run -d --name "$container" --privileged --device=/dev/fuse \
            --user 0:0 --entrypoint /bin/sh "${proxy_args[@]}" \
            -p 127.0.0.1:6443:6443 -p 127.0.0.1:8443:8443/tcp -p 127.0.0.1:8443:8443/udp \
            -p 127.0.0.1:19000:19000 -p 127.0.0.1:19001:19001 \
            -e HTTP_PROXY -e HTTPS_PROXY -e NO_PROXY -e http_proxy -e https_proxy -e no_proxy \
            --mount "type=bind,src=$state/engine,dst=/engine,readonly" \
            --mount "type=bind,src=$state/configs,dst=$state/configs,readonly" \
            --mount "type=bind,src=$state/socket,dst=/codex-socket" \
            --mount "type=volume,src=$volume,dst=/home/rootless/.local/share/docker" \
            "$image" /engine/init.sh
    fi
    local attempt
    for ((attempt=0; attempt<30; attempt++)); do
        if [[ $(inner info --format '{{.Driver}}' 2>/dev/null || true) == fuse-overlayfs ]]; then
            return
        fi
        [[ $(outer inspect -f '{{.State.Running}}' "$container") == true ]] || break
        sleep 1
    done
    outer logs --tail 40 "$container"
    return 1
}

read_config() {
    if [[ ! -r "$state/config-root" ]]; then
        echo 'Run scripts/codex-cloud.sh up first.' >&2
        return 1
    fi
    read -r POC_CONFIG_ROOT < "$state/config-root"
    export POC_CONFIG_ROOT
}

case ${1:-} in
    up)
        prepare_config
        printf '%s\n' "$POC_CONFIG_ROOT" > "$state/config-root"
        start_engine
        dc --profile test config -q
        shift
        DOCKER_HOST="$socket" CONTAINER_ENGINE=docker ./start.sh "$@"
        if [[ ${1:-} != toolbox ]]; then dc cp gateway:/resources/ca.pem "$state/ca.pem"; fi
        ;;
    init)
        read_config
        DOCKER_HOST="$socket" CONTAINER_ENGINE=docker ./init-local.sh
        ;;
    stop)
        read_config
        shift
        DOCKER_HOST="$socket" CONTAINER_ENGINE=docker ./stop.sh "$@"
        ;;
    test)
        read_config
        prepare_config
        for protocol in 2:--http2 3:--http3-only; do
            result=$(curl "${protocol#*:}" --noproxy '*' --cacert "$state/ca.pem" --max-time 15 \
                --resolve httpbun.poc.localhost:8443:127.0.0.1 -fsS -o /dev/null \
                -w '%{http_version} %{http_code}' https://httpbun.poc.localhost:8443/get)
            printf 'HTTP/%s\n' "$result"
            [[ $result == "${protocol%%:*} 200" ]]
        done
        dc run --rm --no-deps -T tests
        dc exec -T toolbox /poc/.venv/bin/python - < tests/verify_kcp_oidc.py
        dc exec -T toolbox /poc/.venv/bin/python - < tests/verify_reload.py
        ;;
    compose)
        read_config
        shift
        dc "$@"
        ;;
    down)
        if outer container inspect "$container" >/dev/null 2>&1; then
            if inner info >/dev/null 2>&1; then
                read_config
                dc --profile test down
            fi
            outer rm -fv "$container"
        fi
        ;;
    *)
        echo "Usage: $0 {up [group...]|init|stop [group]|test|compose <args...>|down}" >&2
        exit 2
        ;;
esac
