#!/usr/bin/env bash
set -euo pipefail
cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
source scripts/host.sh

export POC_PROVIDER=kind
# Podman Desktop can expose podman as the docker command.
runtime=${KIND_EXPERIMENTAL_PROVIDER:-}
if [[ -z $runtime ]]; then
    runtime=docker
    if command -v podman >/dev/null && {
        ! command -v docker >/dev/null ||
        [[ $(command -v docker) -ef $(command -v podman) ]] ||
        [[ $(docker --version 2>/dev/null) == "podman version "* ]]
    }; then
        runtime=podman
    fi
fi
case $runtime in
    docker|podman) export KIND_EXPERIMENTAL_PROVIDER="$runtime" ;;
    *) echo "Unsupported kind provider: $runtime. Use docker or podman." >&2; exit 2 ;;
esac
# Let the Linux daemon select the native kind node, even in a shell set up for cross-builds.
unset DOCKER_DEFAULT_PLATFORM
state="$PWD/.local/$POC_PROVIDER"
assets="$state/assets"
venv="$state/venv"
# Reuse an active interpreter or a checkout-local environment, including on stop and restart.
has_yaml() { "$1" -c 'from hashlib import file_digest; import yaml' 2>/dev/null; }
if ! has_yaml python3; then
    for candidate in "$PWD/.venv" "$venv"; do
        if [[ -x $candidate/bin/python3 ]] && has_yaml "$candidate/bin/python3"; then
            export PATH="$candidate/bin:$PATH"
            break
        fi
    done
fi
cluster="poc-$(printf '%s' "$PWD" | sha256sum | cut -c1-12)"
node="$cluster-control-plane"
kube() { "$runtime" exec -i "$node" kubectl --kubeconfig=/etc/kubernetes/admin.conf "$@"; }

require_runtime() {
    command -v kind >/dev/null || { echo 'Install kind v0.33.0 first.' >&2; exit 1; }
    "$runtime" info >/dev/null
    echo "[kind] Using $runtime"
    python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "Install Python 3.11 or later.")'
}

node_exists() {
    local owner
    owner=$("$runtime" container inspect --format '{{index .Config.Labels "io.x-k8s.kind.cluster"}}' "$node" 2>/dev/null) || return 1
    if [[ $owner != "$cluster" ]]; then
        echo "Container $node does not belong to kind cluster $cluster." >&2
        exit 1
    fi
}

ensure_node_pids() {
    [[ $runtime == podman ]] || return 0
    # The node's cgroup counts threads in every Pod. Inspect before the first
    # exec, since an existing node at the limit cannot start another process.
    local limit
    limit=$(podman inspect -f '{{.HostConfig.PidsLimit}}' "$node")
    if ((limit > 0 && limit < 8192)); then
        echo "[kind] Raising the node PID limit from $limit to 8192"
        podman update --pids-limit 8192 "$node" >/dev/null
    fi
}

start_node() {
    # Only create the private environment while holding the lab lock.
    if ! has_yaml python3; then
        echo "[kind] Installing PyYAML in $venv"
        python3 -m venv "$venv"
        "$venv/bin/python3" -m pip install --disable-pip-version-check PyYAML==6.0.5
        export PATH="$venv/bin:$PATH"
    fi
    install -d -m 755 "$assets"
    install -m 755 scripts/k8s/issuer.sh "$assets"
    if node_exists; then
        if [[ $("$runtime" inspect -f '{{.State.Running}}' "$node") != true ]]; then
            "$runtime" start "$node"
        fi
        ensure_node_pids
        "$runtime" exec "$node" sh /opt/poc/issuer.sh --restore
    else
        # The API must start before cert-manager can issue the Keycloak CA.
        install -d -m 700 "$state/auth"
        printf '%s\n' '{"apiVersion":"apiserver.config.k8s.io/v1","kind":"AuthenticationConfiguration","jwt":[]}' >"$state/auth/authentication.tmp"
        mv -f "$state/auth/authentication.tmp" "$state/auth/authentication.json"
        kind create cluster --name "$cluster" --config k8s/kind.yaml \
            --kubeconfig "$state/kubeconfig" --wait 180s
        ensure_node_pids
    fi
    for _ in {1..90}; do
        if kube get --raw=/readyz --request-timeout=3s >/dev/null 2>&1; then
            kube wait --for=condition=Ready "node/$node" --timeout=90s
            kube -n kube-system rollout status deployment/coredns --timeout=180s
            kube wait --for=create storageclass/standard --timeout=90s
            kube -n local-path-storage rollout status deployment/local-path-provisioner --timeout=180s
            return
        fi
        sleep 1
    done
    echo "Kubernetes API did not become ready on $node." >&2
    return 1
}

build_images() { python3 -m scripts.kind.build "$cluster" "$1"; }

storage() {
    echo "Node: $node"
    kube get pvc -A -l app.kubernetes.io/part-of=infra-poc
    "$runtime" exec "$node" df -h /var
    "$runtime" exec "$node" crictl images
}

down() {
    local result
    "$runtime" info >/dev/null
    if node_exists && [[ $("$runtime" inspect -f '{{.State.Running}}' "$node") == true ]]; then
        stop_workloads
        # Stop remaining system Pods before systemd shuts down containerd.
        "$runtime" exec "$node" bash -euo pipefail -c '
            systemctl stop kubelet
            crictl ps -q | xargs -r -P 8 -n 1 crictl stop --timeout 30 >/dev/null
        ' || echo 'Some containers could not be stopped before node shutdown.' >&2
        "$runtime" stop -t 60 "$node"
        # A halt in the node's PID namespace can report SIGINT (128 + 2).
        result=$("$runtime" inspect -f '{{.State.Status}} {{.State.ExitCode}}' "$node")
        case $result in
            'exited 0'|'exited 130') ;;
            *) echo "Unexpected state after stopping $node: $result" >&2; return 1 ;;
        esac
    fi
}

source scripts/lab.sh
