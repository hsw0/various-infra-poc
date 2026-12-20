# syntax=docker.io/docker/dockerfile:1.29.0@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183

ARG UV_DIGEST=sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f
ARG KUBERNETES_MINOR=v1.37

FROM scratch AS s6-common
ARG KUBERNETES_MINOR
# Kubernetes OBS key DE15B14486CD377B9E876E1A234654DA9A296436, renewed through 2029-02-22.
ADD --checksum=sha256:63eefeef53f8cdf335fea58407ddfc47b2405eefb470f22ea157f7f1c0822f53 \
  https://pkgs.k8s.io/core:/stable:/${KUBERNETES_MINOR}/rpm/repodata/repomd.xml.key /kubernetes-key
ARG S6_OVERLAY_VERSION=3.2.3.2
ADD --checksum=sha256:5379750ed30a84bbd2e2dd74847ba6b5bd29cd0b2e3ea2ec58049b57eb2eda12 \
  https://github.com/just-containers/s6-overlay/releases/download/v${S6_OVERLAY_VERSION}/s6-overlay-noarch.tar.xz /tmp/s6-overlay-noarch.tar.xz

FROM s6-common AS tools-amd64
ADD --checksum=sha256:a70c9527426017d00fa4e6f9d2941d515357a27a7be82e155248ece53bbe5453 \
  https://download.postgresql.org/pub/repos/yum/keys/PGDG-RPM-GPG-KEY-RHEL /pgdg-key
ADD --checksum=sha256:e6befcc96a437a3831386ecfc51808c5d3e939dc5fe3c02ae9284599e8aa2408 \
  https://github.com/just-containers/s6-overlay/releases/download/v${S6_OVERLAY_VERSION}/s6-overlay-x86_64.tar.xz /tmp/s6-overlay.tar.xz
ADD --checksum=sha256:ac462e567f7c46698b1d664bac82627614bcb0d2fc00bb5bf055cc1a04def0c1 \
  https://github.com/envoyproxy/gateway/releases/download/v1.10.1/egctl_v1.10.1_linux_amd64.tar.gz /tmp/egctl.tar.gz

FROM s6-common AS tools-arm64
ADD --checksum=sha256:cc506fa92aa97e8e58f88551a2ec99a61d9d603f7f2c1ae0c06191f58c29979f \
  https://download.postgresql.org/pub/repos/yum/keys/PGDG-RPM-GPG-KEY-AARCH64-RHEL /pgdg-key
ADD --checksum=sha256:b17f17a82e7a515c682a91edaf2ffdabb73f891981b6c1fd712115693a2f8b4c \
  https://github.com/just-containers/s6-overlay/releases/download/v${S6_OVERLAY_VERSION}/s6-overlay-aarch64.tar.xz /tmp/s6-overlay.tar.xz
ADD --checksum=sha256:74c5e3bdbc381abdd64ef6872f23d56b3186f1b825737037d19f84eff20f3877 \
  https://github.com/envoyproxy/gateway/releases/download/v1.10.1/egctl_v1.10.1_linux_arm64.tar.gz /tmp/egctl.tar.gz

FROM tools-${TARGETARCH} AS tools
FROM docker.io/astral/uv:0.14.0@${UV_DIGEST} AS uv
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
RUN --mount=type=cache,id=envoygateway-poc-toolbox-el10-${TARGETARCH},target=/var/cache/dnf,sharing=locked \
    --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem <<'RUNEOF'
set -eux -o pipefail
dnf -y --setopt=install_weak_deps=False install \
  python3.14 jq yq ripgrep iproute socat bind-utils openssl \
  gzip unzip tar xz zstd xxd which /usr/bin/setpriv \
  openssh-server openssh-clients sssd-ad sssd-client adcli krb5-workstation authselect
RUNEOF

RUN --mount=type=cache,id=envoygateway-poc-toolbox-el10-${TARGETARCH},target=/var/cache/dnf,sharing=locked \
    --mount=type=bind,from=tools,source=/pgdg-key,target=/tmp/pgdg-key \
    --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem <<'RUNEOF'
set -eux -o pipefail
dnf -y --setopt=install_weak_deps=False \
  --repofrompath='pgdg17,https://download.postgresql.org/pub/repos/yum/17/redhat/rhel-10-$basearch/' \
  --setopt=pgdg17.gpgcheck=1 --setopt=pgdg17.gpgkey=file:///tmp/pgdg-key \
  install postgresql17
RUNEOF

ARG KUBERNETES_MINOR
RUN --mount=type=cache,id=envoygateway-poc-toolbox-el10-${TARGETARCH},target=/var/cache/dnf,sharing=locked \
    --mount=type=bind,from=tools,source=/kubernetes-key,target=/tmp/kubernetes-key \
    --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem <<'RUNEOF'
set -eux -o pipefail
dnf -y --setopt=install_weak_deps=False \
  --repofrompath="kubernetes,https://pkgs.k8s.io/core:/stable:/${KUBERNETES_MINOR}/rpm/" \
  --setopt=kubernetes.gpgcheck=1 --setopt=kubernetes.gpgkey=file:///tmp/kubernetes-key \
  install kubectl
RUNEOF

ENV UV_LINK_MODE=copy UV_CACHE_DIR=/var/cache/uv UV_PYTHON=/usr/bin/python3.14
ENV PATH="/poc/.venv/bin:/usr/pgsql-17/bin:${PATH}:/poc/bootstrap/bin" PYTHONDONTWRITEBYTECODE=1
WORKDIR /poc
RUN --mount=type=bind,from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=bind,source=uv.lock,target=/poc/uv.lock \
    --mount=type=cache,id=envoygateway-poc-uv-${TARGETARCH},target=/var/cache/uv,sharing=locked \
    --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem \
    uv sync --all-packages --frozen --no-install-workspace --compile-bytecode \
        --preview-features frozen-lockfile --system-certs
RUN --network=none --mount=type=bind,target=/tmp/build \
    --mount=type=bind,from=tools,source=/tmp,target=/tmp/tools \
    --mount=type=bind,from=crds,source=/poc/crds,target=/tmp/crds <<'RUNEOF'
set -eux -o pipefail
tar -xzf /tmp/tools/egctl.tar.gz --no-same-owner --strip-components=3 -C /usr/local/bin "bin/linux/${TARGETARCH}/egctl"
chmod 0555 /usr/local/bin/egctl
install -d -m 0755 /poc/crds
install -m 0444 /tmp/crds/*.yaml /poc/crds/
tar -C / -Jxpf /tmp/tools/s6-overlay-noarch.tar.xz
tar -C / -Jxpf /tmp/tools/s6-overlay.tar.xz
cd /tmp/build/toolbox/image
install -m 0644 krb5.conf /etc/krb5.conf
install -m 0644 sshd.conf /etc/ssh/sshd_config.d/00-toolbox.conf
install -g sssd -m 0640 sssd.conf /etc/sssd/sssd.conf
install -m 0755 join-domain /usr/local/sbin/
install -m 0755 login /usr/local/bin/toolbox-ssh
useradd --no-create-home --user-group --shell /bin/bash tester
authselect select sssd --force
ln -s /var/lib/poc/toolbox/krb5.keytab /etc/krb5.keytab
# Preserve the package's directory layout and permissions for the SSSD tmpfs.
mv /var/lib/sss /usr/share/sss-empty
printf '%s\n' 'session required pam_mkhomedir.so umask=0077' >>/etc/pam.d/sshd
for name in sshd sssd; do
  service=/etc/s6-overlay/s6-rc.d/$name
  install -d "$service/dependencies.d"
  printf '%s\n' longrun > "$service/type"
  install -m 0755 "$name.run" "$service/run"
  touch "$service/dependencies.d/base" "/etc/s6-overlay/user-bundles.d/user/contents.d/$name"
done
RUNEOF

COPY --from=wait4x --chown=0:0 --chmod=0555 /usr/bin/wait4x /usr/local/bin/wait4x
COPY --from=valkey --chown=0:0 --chmod=0555 /usr/local/bin/valkey-cli /usr/local/bin/valkey-cli

ENV S6_READ_ONLY_ROOT=1 S6_BEHAVIOUR_IF_STAGE2_FAILS=2
STOPSIGNAL SIGTERM
CMD ["/init"]
