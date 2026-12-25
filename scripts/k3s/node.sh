#!/bin/sh
set -eu

# The snapshotter creates the root of new layers with the inherited umask.
# A private 0700 root prevents CoreDNS and other non-root images from starting.
umask 022
export GOMAXPROCS=2
NO_PROXY="${NO_PROXY:-},127.0.0.1,localhost,.poc.localhost,.svc,.cluster.local,10.42.0.0/16,10.43.0.0/16,$(hostname -i)"
export NO_PROXY no_proxy="$NO_PROXY"
install -d -m 700 /var/lib/poc/node /etc/rancher
install -D -m 644 /opt/poc/20-image-pulls.conf "$K3S_DATA_DIR/agent/etc/kubelet.conf.d/20-image-pulls.conf"
ln -sfn /var/lib/poc/node /etc/rancher/node
# Kube-apiserver reloads its authenticators when bootstrap publishes the issuer CA.
auth=/var/lib/poc/node/authentication.json
if [ ! -f "$auth" ]; then
    printf '%s\n' '{"apiVersion":"apiserver.config.k8s.io/v1","kind":"AuthenticationConfiguration","jwt":[]}' > "$auth"
fi
# Docker regenerates /etc/hosts when the node starts.
sh /opt/poc/issuer.sh --restore
# This Codex Cloud node bypasses dockerd-entrypoint.sh. Use the image's legacy
# tools because iptables-nft fails on kube-proxy's full ruleset (EMSGSIZE).
export PATH="/usr/local/sbin/.iptables-legacy:$PATH"
if ! iptables-restore --version | grep -F '(legacy)'; then
    echo 'The Codex Cloud node requires iptables-legacy.' >&2
    exit 1
fi

# Codex Cloud lacks xt_physdev for kube-router. Only the node fetches images.
# Keep new connections from the Pod bridge off the outer network.
iptables -I FORWARD -i cni0 -o eth0 -m conntrack --ctstate NEW -j REJECT
exec k3s server --node-name=poc --snapshotter=fuse-overlayfs --flannel-backend=host-gw \
    --system-default-registry=docker.io \
    --disable=traefik,servicelb,metrics-server,gateway-api-crd \
    --default-local-storage-path=/var/lib/poc/storage \
    --disable-helm-controller --disable-network-policy \
    --kube-apiserver-arg="authentication-config=$auth" \
    --kube-apiserver-arg=service-account-jwks-uri=https://kubernetes.default.svc/openid/v1/jwks \
    --kube-proxy-arg=conntrack-max-per-core=0 \
    --kubelet-arg=feature-gates=KubeletInUserNamespace=true \
    --kubelet-arg=cgroups-per-qos=false --kubelet-arg=enforce-node-allocatable=
