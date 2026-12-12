# syntax=docker.io/docker/dockerfile:1.29.0@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183

ARG UV_DIGEST=sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d
ARG GATEWAY_DIGEST=sha256:2a44052a88f02ae07e693543b19f88a8b800e6487433b9ec63d3eefff05cf9fd
FROM scratch AS egctl-amd64
ADD --checksum=sha256:ac462e567f7c46698b1d664bac82627614bcb0d2fc00bb5bf055cc1a04def0c1 \
  https://github.com/envoyproxy/gateway/releases/download/v1.10.1/egctl_v1.10.1_linux_amd64.tar.gz /tmp/egctl.tar.gz

FROM scratch AS egctl-arm64
ADD --checksum=sha256:74c5e3bdbc381abdd64ef6872f23d56b3186f1b825737037d19f84eff20f3877 \
  https://github.com/envoyproxy/gateway/releases/download/v1.10.1/egctl_v1.10.1_linux_arm64.tar.gz /tmp/egctl.tar.gz

FROM egctl-${TARGETARCH} AS egctl
FROM registry.k8s.io/kubectl:v1.37.3@sha256:82f06779a0dcd86225ffdb96c005418b9716093a39907a5ecf686d7a22e6b788 AS kubectl
FROM docker.io/envoyproxy/gateway:v1.10.1@${GATEWAY_DIGEST} AS certgen
FROM docker.io/astral/uv:0.13.9@${UV_DIGEST} AS uv
FROM docker.io/valkey/valkey:9.2.2@sha256:1789cb9924bde095461d6d1f4543deefa5929aaff7808a86f4b8f0f275a60b91 AS valkey
FROM docker.io/wait4x/wait4x:3.7.3@sha256:aae91ea65a38117ac07c84c7e1122691ac91c3b60529edcb8fe62292d105d8ff AS wait4x

FROM scratch AS crds
ADD --chmod=0444 --checksum=sha256:72f549ff57416e2e1085c5be1718f5f86108aa75ac39b4bc27c1c7aef1497127 \
  https://github.com/kubernetes-sigs/gateway-api/releases/download/v1.6.3/experimental-install.yaml /poc/crds/gateway-api.yaml
ADD --chmod=0444 --checksum=sha256:c312f475e7662dc8cc2c29f2d3cf23f7711bec6432e20026b7ab62d697bd8757 \
  https://github.com/envoyproxy/gateway/releases/download/v1.10.1/envoy-gateway-crds.yaml /poc/crds/envoy-gateway.yaml

FROM docker.io/almalinux/10-toolbox:10.3@sha256:6e37c1eae6c57189c8d90bd6b35497405df34e1f766ea7e6498e4afbb98a5e4f
ENV LANG=C LC_CTYPE=C.UTF8 LC_COLLATE=C TZ=:/etc/localtime
ARG TARGETARCH
RUN --mount=type=cache,id=toolbox-el10-${TARGETARCH},target=/var/cache/dnf,sharing=locked \
    --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem <<'RUNEOF'
set -eu
dnf -y --setopt=install_weak_deps=False install \
  systemd python3.14 jq yq ripgrep iproute socat bind-utils openssl \
  gzip unzip tar zstd xxd which
RUNEOF

ENV UV_LINK_MODE=copy UV_CACHE_DIR=/var/cache/uv UV_PYTHON=/usr/bin/python3.14
ENV PATH="/poc/.venv/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1
WORKDIR /poc
RUN --mount=type=bind,from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=bind,source=uv.lock,target=/poc/uv.lock \
    --mount=type=cache,id=claim-shedding-uv-${TARGETARCH},target=/var/cache/uv,sharing=locked \
    --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem \
    uv sync --package bootstrap --frozen --no-install-workspace --compile-bytecode \
        --preview-features frozen-lockfile --system-certs
RUN --network=none --mount=type=bind,target=/tmp/build \
    --mount=type=bind,from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=bind,from=egctl,source=/tmp/egctl.tar.gz,target=/tmp/egctl.tar.gz \
    --mount=type=bind,from=crds,source=/poc/crds,target=/tmp/crds <<'RUNEOF'
set -eu
UV_PROJECT_ENVIRONMENT=/poc/.venv uv sync --project /tmp/build --package bootstrap --locked --no-cache
tar -xzf /tmp/egctl.tar.gz --no-same-owner --strip-components=3 -C /usr/local/bin "bin/linux/${TARGETARCH}/egctl"
chmod 0555 /usr/local/bin/egctl
install -d -m 0755 /poc/crds
install -m 0444 /tmp/crds/*.yaml /poc/crds/
install -m 0644 /tmp/build/toolbox/bootstrap.service /etc/systemd/system/
: > /etc/machine-id
systemctl mask dev-hugepages.mount sys-kernel-config.mount sys-fs-fuse-connections.mount \
  systemd-remount-fs.service systemd-sysctl.service \
  systemd-udev-trigger.service systemd-udevd.service \
  systemd-random-seed.service systemd-machine-id-commit.service
systemctl disable dnf-makecache.timer
systemctl enable bootstrap.service
systemctl set-default multi-user.target
RUNEOF

COPY --from=kubectl --chown=0:0 --chmod=0555 /bin/kubectl /usr/local/bin/kubectl
COPY --from=wait4x --chown=0:0 --chmod=0555 /usr/bin/wait4x /usr/local/bin/wait4x
COPY --from=valkey --chown=0:0 --chmod=0555 /usr/local/bin/valkey-cli /usr/local/bin/valkey-cli
COPY --from=certgen --chown=0:0 --chmod=0555 /usr/local/bin/envoy-gateway /usr/local/bin/envoy-gateway

STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
