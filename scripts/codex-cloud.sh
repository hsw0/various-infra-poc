#!/usr/bin/env bash
set -euo pipefail

unset DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH BUILDX_BUILDER
cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
source scripts/host.sh
export POC_PROVIDER=codex-cloud
state="$PWD/.local/$POC_PROVIDER"
checkout_id=$(printf '%s' "$PWD" | sha256sum | cut -c1-12)
node="envoygateway-cloud-$checkout_id-k3s"
volume="$node-data-v5"
assets="$state/k3s"
image=docker.io/library/docker:29.10.2-dind-rootless@sha256:e56c5ebc87cf108b571f65b11955793eeeda593c7ef40565e368a222c28f9ad9
outer() { docker --host=unix:///var/run/docker.sock "$@"; }
kube() { outer exec -i "$node" k3s kubectl "$@"; }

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
    install -d -m 755 "$assets"
    install -m 755 scripts/k3s/{node,crun}.sh scripts/k8s/issuer.sh "$assets"
    install -m 644 scripts/k3s/20-image-pulls.conf "$assets"
    if outer container inspect "$node" >/dev/null 2>&1; then
        if [[ $(outer inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/poc"}}{{.Name}}{{end}}{{end}}' "$node") != "$volume" ]]; then
            echo "Stop the previous node with POC_PROVIDER=codex-cloud ./poc down before starting the new volume." >&2
            exit 1
        fi
    else
        download k3s ad6b0a993104a25431e33689048daa021c446e0dbe084da22ab3efe4cea65107 \
            https://github.com/k3s-io/k3s/releases/download/v1.37.4%2Bk3s1/k3s
        download crun 5774caf8c8829ddd80581b8cb43b49ead741bc07d647c80b857d66674764bae7 \
            https://github.com/containers/crun/releases/download/1.32/crun-1.32-linux-amd64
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
    echo "Check the k3s container logs locally for $node. Run POC_PROVIDER=codex-cloud ./poc down before retrying a stopped node." >&2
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

require_runtime() {
    if [[ $(id -u) != 1000 || $(uname -m) != x86_64 || ! -c /dev/fuse ]] ||
        ! outer info --format '{{json .SecurityOptions}}' | grep '"name=rootless"' >/dev/null; then
        echo 'This lab requires x86_64, UID 1000, /dev/fuse and rootless Docker.' >&2
        exit 1
    fi
}

storage() {
    echo "Node: $node   Volume: $volume"
    kube get pvc -A -l app.kubernetes.io/part-of=infra-poc
    echo "Host binaries and configuration (KiB)"
    du -sk .local/codex-cloud/k3s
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
}

down() {
    if outer container inspect "$node" >/dev/null 2>&1; then
        if [[ $(outer inspect -f '{{.State.Running}}' "$node") == true ]]; then
            stop_workloads
            outer stop -t 30 "$node"
        fi
        outer rm -v "$node"
    fi
}

source scripts/lab.sh
