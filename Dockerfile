# syntax=docker.io/docker/dockerfile:1.29.0@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183

ARG UV_DIGEST=sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d
ARG ALMA_DIGEST=sha256:37494fde965664316a6ce8579baec3bd9830ce150278ac1d39a94a06fbd35243
FROM docker.io/astral/uv:0.13.9@${UV_DIGEST} AS uv
FROM docker.io/library/golang:1.27.5-alpine@sha256:116c17d8c68fa18fe4d06e6701246279c4640780f2b45d91282fa33b3bc8e3b1 AS rls-build
RUN --mount=type=bind,source=loadshed,target=/src \
    --mount=type=cache,target=/go/pkg/mod \
    --mount=type=cache,target=/root/.cache/go-build \
    --mount=type=secret,id=build_ca,target=/etc/ssl/certs/ca-certificates.crt \
    cd /src && CGO_ENABLED=0 sh build.sh /rls

FROM scratch AS rls
COPY --from=rls-build /rls /rls
USER 10001:10001
ENTRYPOINT ["/rls"]

FROM docker.io/almalinux/10-minimal:10.3@${ALMA_DIGEST} AS tests
ENV LANG=C LC_CTYPE=C.UTF8 LC_COLLATE=C TZ=:/etc/localtime

COPY --from=uv --chown=0:0 /uv /usr/local/bin/
WORKDIR /poc
ARG TARGETARCH
RUN --mount=type=cache,id=claim-shedding-el10-${TARGETARCH},target=/var/cache/dnf,sharing=locked \
    --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem <<'RUNEOF'
set -eu
microdnf -y --setopt=cachedir=/var/cache/dnf --setopt=install_weak_deps=0 install python3.14
RUNEOF
RUN --network=none <<'RUNEOF'
set -eu
printf '%s\n' 'poc:x:10001:' >>/etc/group
printf '%s\n' 'poc:x:10001:10001:PoC runner:/home/poc:/sbin/nologin' >>/etc/passwd
install -d -m 0755 /home/poc
RUNEOF
COPY --chmod=0444 uv.lock ./
ENV UV_LINK_MODE=copy UV_CACHE_DIR=/var/cache/uv UV_PYTHON=/usr/bin/python3.14
ENV PATH="/poc/.venv/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1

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
