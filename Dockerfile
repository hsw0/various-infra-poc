# syntax=docker.io/docker/dockerfile:1.29.0@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183

ARG UV_DIGEST=sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d
ARG ALMA_DIGEST=sha256:37494fde965664316a6ce8579baec3bd9830ce150278ac1d39a94a06fbd35243
ARG GATEWAY_DIGEST=sha256:2a44052a88f02ae07e693543b19f88a8b800e6487433b9ec63d3eefff05cf9fd
FROM registry.k8s.io/kubectl:v1.37.3@sha256:82f06779a0dcd86225ffdb96c005418b9716093a39907a5ecf686d7a22e6b788 AS kubectl
FROM docker.io/envoyproxy/gateway:v1.10.1@${GATEWAY_DIGEST} AS certgen
FROM docker.io/astral/uv:0.13.9@${UV_DIGEST} AS uv
FROM docker.io/almalinux/10-minimal:10.3@${ALMA_DIGEST} AS runtime
ENV LANG=C LC_CTYPE=C.UTF8 LC_COLLATE=C TZ=:/etc/localtime

COPY --from=uv --chown=0:0 /uv /usr/local/bin/
WORKDIR /poc
ARG TARGETARCH
RUN --mount=type=cache,id=claim-shedding-el10-${TARGETARCH},target=/var/cache/dnf,sharing=locked \
    --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem <<'RUNEOF'
set -eu
microdnf -y --setopt=cachedir=/var/cache/dnf --setopt=install_weak_deps=0 install python3
RUNEOF
RUN --network=none <<'RUNEOF'
set -eu
printf '%s\n' 'poc:x:10001:' >>/etc/group
printf '%s\n' 'poc:x:10001:10001:PoC runner:/home/poc:/sbin/nologin' >>/etc/passwd
install -d -m 0755 /home/poc
RUNEOF
COPY --chmod=0444 uv.lock ./
ENV UV_LINK_MODE=copy UV_CACHE_DIR=/var/cache/uv UV_PYTHON=/usr/bin/python3
ENV PATH="/poc/.venv/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1

FROM runtime AS bootstrap
COPY --from=kubectl --chown=0:0 --chmod=0555 /bin/kubectl /usr/local/bin/kubectl
RUN --network=none install -d -m 0755 /poc/crds
ADD --chmod=0444 --checksum=sha256:72f549ff57416e2e1085c5be1718f5f86108aa75ac39b4bc27c1c7aef1497127 \
  https://github.com/kubernetes-sigs/gateway-api/releases/download/v1.6.3/experimental-install.yaml /poc/crds/gateway-api.yaml
ADD --chmod=0444 --checksum=sha256:c312f475e7662dc8cc2c29f2d3cf23f7711bec6432e20026b7ab62d697bd8757 \
  https://github.com/envoyproxy/gateway/releases/download/v1.10.1/envoy-gateway-crds.yaml /poc/crds/envoy-gateway.yaml
RUN --mount=type=cache,id=claim-shedding-uv-${TARGETARCH},target=/var/cache/uv,sharing=locked \
    --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem \
    uv sync --package bootstrap --frozen --no-install-workspace --compile-bytecode \
        --preview-features frozen-lockfile --system-certs
COPY --parents --chmod=a=rX pyproject.toml */pyproject.toml ./
RUN --network=none uv sync --package bootstrap --locked --no-cache
COPY --from=certgen --chown=0:0 /usr/local/bin/envoy-gateway /usr/local/bin/
COPY --chmod=0555 bootstrap/kcp.sh /usr/local/bin/init-kcp
COPY --chmod=0444 bootstrap/*.py ./bootstrap/
CMD ["python", "-m", "bootstrap"]

FROM runtime AS tests
RUN --mount=type=cache,id=claim-shedding-uv-${TARGETARCH},target=/var/cache/uv,sharing=locked \
    --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem \
    uv sync --package tests --frozen --no-install-workspace --compile-bytecode \
        --preview-features frozen-lockfile --system-certs
COPY --parents --chmod=a=rX pyproject.toml */pyproject.toml ./
RUN --network=none uv sync --package tests --locked --no-cache
COPY --chmod=0444 loadshed/*.py ./loadshed/
COPY --chmod=0444 tests/*.py ./tests/
USER 10001:10001
CMD ["sh", "-ec", "python -m unittest discover -s tests && python -m tests.verify && exec python -m tests.verify_login"]
