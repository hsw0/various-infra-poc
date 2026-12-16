# syntax=docker.io/docker/dockerfile:1.29.0@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
ARG ALMA_DIGEST=sha256:37494fde965664316a6ce8579baec3bd9830ce150278ac1d39a94a06fbd35243

FROM scratch AS tini-amd64
ADD --chmod=0555 --checksum=sha256:93dcc18adc78c65a028a84799ecf8ad40c936fdfc5f2a57b1acda5a8117fa82c \
  https://github.com/krallin/tini/releases/download/v0.19.0/tini-amd64 /tini

FROM scratch AS tini-arm64
ADD --chmod=0555 --checksum=sha256:07952557df20bfd2a95f9bef198b445e006171969499a1d361bd9e6f8e5e0e81 \
  https://github.com/krallin/tini/releases/download/v0.19.0/tini-arm64 /tini

FROM tini-${TARGETARCH} AS tini

FROM docker.io/almalinux/10-minimal:10.3@${ALMA_DIGEST} AS base

FROM base AS runtime
ARG TARGETARCH
ENV LANG=C LC_CTYPE=C.UTF8 LC_COLLATE=C TZ=:/etc/localtime
RUN --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem \
    --mount=type=cache,id=el10-microdnf-${TARGETARCH},target=/var/cache/dnf,sharing=locked <<'RUNEOF'
set -eu
microdnf -y --setopt=cachedir=/var/cache/dnf \
  --setopt=install_weak_deps=0 install nodejs24
RUNEOF
RUN --network=none ln -s /usr/bin/node-24 /usr/local/bin/node

FROM scratch AS pnpm-amd64
ADD --checksum=sha256:55813b04f78ed8baf7ab572cf998ab7707399a1a64cf53accb231455108d05e9 \
  https://registry.npmjs.org/@pnpm/exe.linux-x64/-/exe.linux-x64-12.29.0.tgz /pnpm.tgz

FROM scratch AS pnpm-arm64
ADD --checksum=sha256:a392d3421b185f5c4eb08b19a6e80db6be94152da546136fa90581878efb6943 \
  https://registry.npmjs.org/@pnpm/exe.linux-arm64/-/exe.linux-arm64-12.29.0.tgz /pnpm.tgz

FROM pnpm-${TARGETARCH} AS pnpm
FROM runtime AS dependencies
WORKDIR /app
RUN --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem \
    --mount=type=cache,id=el10-microdnf-${TARGETARCH},target=/var/cache/dnf,sharing=locked <<'RUNEOF'
set -eu
microdnf -y --setopt=cachedir=/var/cache/dnf \
  --setopt=install_weak_deps=0 install tar gzip unzip
RUNEOF
COPY --from=pnpm /pnpm.tgz /tmp/pnpm.tgz
RUN --network=none tar -xzf /tmp/pnpm.tgz -C /usr/local/bin --strip-components=1 package/pnpm
COPY src/package.json src/pnpm-workspace.yaml src/pnpm-lock.yaml ./
COPY --parents src/./packages/*/package.json src/./plugins/*/package.json ./
RUN --mount=type=cache,target=/pnpm/store \
    --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem <<'RUNEOF'
set -eu
pnpm install --store-dir /pnpm/store --frozen-lockfile --ignore-scripts
RUNEOF

# Package the API contracts with the versions of the services they describe.
FROM dependencies AS catalog
COPY src/examples/api examples/api
ADD --checksum=sha256:3281c4cf0543a8249ccabd13dc4f9d233f84b976f7d06e47106a38fa0971f50e \
  https://repo.maven.apache.org/maven2/org/keycloak/keycloak-api-docs-dist/26.8.2/keycloak-api-docs-dist-26.8.2.zip /tmp/keycloak-docs.zip
RUN --network=none unzip -p /tmp/keycloak-docs.zip keycloak-api-docs-26.8.2/rest-api/openapi.json >examples/api/keycloak.json
ARG GROUPER_SOURCE=https://raw.githubusercontent.com/Internet2/grouper/d42091e940f433106ceb8621cce734b195e7468f
ADD --checksum=sha256:8a8046d02e05fd9d8025e6c6f497683b1b671e16a1c24db645eff3672e4f9c10 \
  ${GROUPER_SOURCE}/grouper-ws/grouper-ws/webapp/docs/index.json /app/examples/api/grouper-ws.json
ARG SCIM_SOURCE=https://raw.githubusercontent.com/api-commons/identity/3887bac66113926820d1352516fd90bb095fd0d0
ADD --checksum=sha256:bd9006d6d2888febde591f0a32764ec10fa268423a332e90c580b3e5abd59cb4 \
  ${SCIM_SOURCE}/standard/scim-2.0/openapi.yml /app/examples/api/scim.yaml

FROM dependencies AS build
ADD --checksum=sha256:0f6b0d14e85aa82deb4cec0191420ee406c9af51df541af1ad0ae48261529dca \
  https://registry.npmjs.org/@backstage/create-app/-/create-app-0.9.4.tgz /tmp/create-app.tgz
RUN --network=none <<'RUNEOF'
set -eu
template=package/templates/default-app
tar -xzf /tmp/create-app.tgz --strip-components=3 \
  "$template/packages/app/src/index.tsx" \
  "$template/packages/app/src/modules/nav/index.ts" \
  "$template/packages/app/src/modules/nav/SidebarLogo.tsx" \
  "$template/packages/app/src/modules/nav/LogoFull.tsx" \
  "$template/packages/app/src/modules/nav/LogoIcon.tsx" \
  "$template/packages/app/public"
RUNEOF
COPY src/backstage.json src/app-config.yaml src/tsconfig.json ./
COPY src/packages packages
COPY src/plugins plugins
COPY src/plugins/api-docs-module-scalar/public/ packages/app/public/scalar/
ADD --checksum=sha256:89780de007c6cc852d912f8a00be62e6084d8e88a11272b10b2c1020e9ade549 \
  https://registry.npmjs.org/@scalar/api-reference/-/api-reference-1.88.0.tgz /tmp/scalar.tgz
RUN --network=none <<'RUNEOF'
set -eu
tar -xzf /tmp/scalar.tgz -C packages/app/public/scalar --strip-components=3 --exclude='*.map' \
  package/dist/browser/standalone.js package/dist/browser/chunks
node_modules/.bin/tsc --noEmit
BACKSTAGE_BASE_URL=http://localhost:3000 pnpm --filter app build
RUNEOF

FROM runtime
ENV NODE_ENV=production NODE_OPTIONS=--no-node-snapshot
WORKDIR /app
# Install directly into the runtime layer. A BuildKit cache mount can be evicted
# independently of the development install, especially on small Cloud disks.
COPY --chmod=0444 src/package.json src/backstage.json src/app-config.yaml ./
COPY --parents --chmod=0644 src/./packages/*/package.json src/./plugins/*/package.json ./
RUN --mount=type=bind,from=dependencies,source=/usr/local/bin/pnpm,target=/usr/local/bin/pnpm \
    --mount=type=bind,source=src/pnpm-workspace.yaml,target=/app/pnpm-workspace.yaml \
    --mount=type=bind,source=src/pnpm-lock.yaml,target=/app/pnpm-lock.yaml \
    --mount=type=cache,target=/pnpm/store \
    --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem \
    pnpm install --store-dir /pnpm/store --prod --prefer-offline --frozen-lockfile --ignore-scripts
COPY --chmod=u=rwX,go=rX src/packages ./packages
COPY --chmod=u=rwX,go=rX src/plugins ./plugins
COPY --chmod=u=rwX,go=rX --from=build /app/packages/app/dist ./packages/app/dist
COPY --chown=0:0 --chmod=0444 --from=catalog /app/examples/api/ ./examples/api/
# COPY --chmod also sets the mode of parent directories it creates.
RUN --network=none chmod 0755 packages plugins examples examples/api
USER 1000:1000
RUN --network=none test -r packages/backend/src/index.ts && test -r examples/api/grouper.yaml && \
    test -r packages/app/dist/scalar/reference.html && test -r packages/app/dist/scalar/reference.js
COPY --from=tini /tini /usr/local/bin/tini
ENTRYPOINT ["/usr/local/bin/tini", "-s", "-v", "-g", "--"]
CMD ["sh", "-ec", "node plugins/api-test-backend/api-catalog.mjs && exec node packages/backend/src/index.ts --config app-config.yaml --config app-config.backend.yaml"]
