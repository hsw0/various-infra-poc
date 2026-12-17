#!/usr/bin/env bash
set -euo pipefail

unset DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH COMPOSE_FILE BUILDX_BUILDER POC_TEST_ROOT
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
copy_gateway_ca() { dc cp gateway:/resources/ca.pem "$state/ca.pem"; }

prepare_config() (
    mkdir -p "$state/configs"
    archive=$(mktemp "$state/configs/.archive.XXXXXXXX")
    staging=
    trap 'rm -f -- "$archive"; if [[ -n $staging ]]; then rm -rf -- "$staging"; fi' EXIT
    bash scripts/export-config.sh "$@" >"$archive"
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

start_engine() {
    if [[ $(id -u) != 1000 || $(uname -m) != x86_64 || ! -c /dev/fuse ]]; then
        echo 'This launcher requires Codex Cloud x86_64, UID 1000, and /dev/fuse.' >&2
        return 1
    fi
    if outer container inspect "$container" >/dev/null 2>&1; then
        local mounted
        mounted=$(outer inspect -f '{{range .Mounts}}{{if eq .Destination "/home/rootless/.local/share/docker"}}{{.Name}}{{end}}{{end}}' "$container")
        if [[ "$mounted" != "$volume" ]]; then
            echo "Existing engine uses $mounted. Requested $volume. Check CODEX_CLOUD_DATA_VOLUME." >&2
            return 1
        fi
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
    for ((attempt = 0; attempt < 30; attempt++)); do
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
        echo 'Run bash scripts/codex-cloud.sh prepare or up first.' >&2
        return 1
    fi
    read -r POC_CONFIG_ROOT <"$state/config-root"
    export POC_CONFIG_ROOT
}

prepare_cloud() {
    POC_CONFIG_ROOT=$(prepare_config)
    export POC_CONFIG_ROOT
    start_engine
    dc --profile test config -q
    printf '%s\n' "$POC_CONFIG_ROOT" >"$state/config-root"
}

# A second checkout can have only 16 GiB free even with fuse-overlayfs.
# Only release build cache created here, never a previous run's cache.
build_portal() {
    local available compact=false volumes cache
    local services=(toolbox gateway extension keycloak)
    if [[ $1 == all ]]; then services+=(mock-metrics rls); fi
    available=$(df -Pk "$state" | awk 'NR == 2 {print $4}')
    if ((available < 20 * 1024 * 1024)) && [[ $volume == "$container-data" ]] \
        && [[ $(inner info --format '{{.Images}}:{{.Containers}}') == 0:0 ]]; then
        volumes=$(inner volume ls -q)
        cache=$(inner buildx du --builder default --filter type=exec.cachemount --format '{{.ID}}')
        if [[ -z $volumes && -z $cache ]]; then compact=true; fi
    fi
    echo "[build] Backstage (compact=$compact)"
    dc build backstage
    if $compact; then
        echo '[build] Release package downloads, keep installed Backstage layers'
        inner buildx prune --builder default --filter type=exec.cachemount --force
    fi
    dc --parallel 2 build "${services[@]}" grouper-web relay
    if $compact; then
        echo '[build] Release remaining package downloads'
        inner buildx prune --builder default --filter type=exec.cachemount --force
    fi
    export POC_PREBUILT=1
}

case ${1:-} in
    prepare)
        prepare_cloud
        printf 'engine=%s data=%s\n' "$container" "$volume"
        inner info --format 'inner storage={{.Driver}} cgroup={{.CgroupDriver}} images={{.Images}} containers={{.Containers}}'
        inner volume ls -q | awk 'END { print "inner volumes=" NR }'
        ;;
    up)
        prepare_cloud
        shift
        if [[ ($* == all || $* == backstage) && ${POC_PREBUILT:-0} != 1 ]]; then
            build_portal "$1"
        fi
        DOCKER_HOST="$socket" CONTAINER_ENGINE=docker ./start.sh "$@"
        if [[ ${1:-} != toolbox ]]; then copy_gateway_ca; fi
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
        DOCKER_HOST="$socket" CONTAINER_ENGINE=docker sh test/valkey-acl.sh
        POC_TEST_ROOT=$(prepare_config --tests)
        export POC_TEST_ROOT
        # The checkout can be reused with a different project or a new gateway volume.
        copy_gateway_ca
        for protocol in 2:--http2 3:--http3-only; do
            result=$(curl "${protocol#*:}" --noproxy '*' --cacert "$state/ca.pem" --max-time 15 \
                --resolve httpbun.poc.localhost:8443:127.0.0.1 -fsS -o /dev/null \
                -w '%{http_version} %{http_code}' https://httpbun.poc.localhost:8443/get)
            printf 'HTTP/%s\n' "$result"
            [[ $result == "${protocol%%:*} 200" ]]
        done
        dc run --rm --no-deps -T tests
        dc exec -T toolbox /poc/.venv/bin/python - <"$POC_TEST_ROOT/tests/verify_kcp_oidc.py"
        dc exec -T toolbox /poc/.venv/bin/python - <"$POC_TEST_ROOT/tests/verify_reload.py"
        ;;
    compose)
        read_config
        shift
        dc "$@"
        ;;
    run)
        # Host-side tests spawn docker compose themselves. Keep the caller's Docker context intact.
        read_config
        shift
        if [[ $# == 0 ]]; then
            echo "Usage: $0 run <command> [args...]" >&2
            exit 2
        fi
        export DOCKER_HOST="$socket" CONTAINER_ENGINE=docker
        exec -- "$@"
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
        echo "Usage: $0 {prepare|up [group...]|init|stop [group]|test|compose <args...>|run <command> [args...]|down}" >&2
        exit 2
        ;;
esac
