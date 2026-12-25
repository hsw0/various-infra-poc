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
ADD --checksum=sha256:a380c12cb70d0f40b1e632ca1d19d9c1be6b95bfa885df284e11b3e04c9eeeef \
  https://registry.npmjs.org/@pnpm/exe.linux-x64/-/exe.linux-x64-12.30.1.tgz /pnpm.tgz

FROM scratch AS pnpm-arm64
ADD --checksum=sha256:97778eb737c7425ee4a3637d9e83ab9b1631cfd471efd68debd3fef686fac200 \
  https://registry.npmjs.org/@pnpm/exe.linux-arm64/-/exe.linux-arm64-12.30.1.tgz /pnpm.tgz

FROM pnpm-${TARGETARCH} AS pnpm
FROM runtime AS tools
WORKDIR /app
RUN --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem \
    --mount=type=cache,id=el10-microdnf-${TARGETARCH},target=/var/cache/dnf,sharing=locked <<'RUNEOF'
set -eu
microdnf -y --setopt=cachedir=/var/cache/dnf \
  --setopt=install_weak_deps=0 install tar gzip unzip
RUNEOF
COPY --from=pnpm /pnpm.tgz /tmp/pnpm.tgz
RUN --network=none tar -xzf /tmp/pnpm.tgz -C /usr/local/bin --strip-components=1 package/pnpm

FROM tools AS dependencies
COPY image/src/package.json image/src/pnpm-workspace.yaml image/src/pnpm-lock.yaml ./
COPY --parents image/src/./packages/*/package.json image/src/./plugins/*/package.json ./
RUN --mount=type=cache,id=backstage-pnpm-${TARGETARCH},target=/pnpm/store \
    --mount=type=cache,id=backstage-metadata,target=/root/.cache/pnpm \
    --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem <<'RUNEOF'
set -eu
pnpm install --store-dir /pnpm/store --prefer-offline --frozen-lockfile --ignore-scripts
RUNEOF

# Package the API contracts with the versions of the services they describe.
FROM tools AS catalog
COPY image/src/examples/api examples/api
ADD --checksum=sha256:e6e2044ab65d5c4a685333ed730a5bb81514d061f96b71b53e476a3aeb56aae4 \
  https://repo.maven.apache.org/maven2/org/keycloak/keycloak-api-docs-dist/26.8.4/keycloak-api-docs-dist-26.8.4.zip /tmp/keycloak-docs.zip
RUN --network=none unzip -p /tmp/keycloak-docs.zip keycloak-api-docs-26.8.4/rest-api/openapi.json >examples/api/keycloak.json
ARG GROUPER_SOURCE=https://raw.githubusercontent.com/Internet2/grouper/d42091e940f433106ceb8621cce734b195e7468f
ADD --checksum=sha256:8a8046d02e05fd9d8025e6c6f497683b1b671e16a1c24db645eff3672e4f9c10 \
  ${GROUPER_SOURCE}/grouper-ws/grouper-ws/webapp/docs/index.json /app/examples/api/grouper-ws.json
ARG SCIM_SOURCE=https://raw.githubusercontent.com/api-commons/identity/3887bac66113926820d1352516fd90bb095fd0d0
ADD --checksum=sha256:bd9006d6d2888febde591f0a32764ec10fa268423a332e90c580b3e5abd59cb4 \
  ${SCIM_SOURCE}/standard/scim-2.0/openapi.yml /app/examples/api/scim.yaml

FROM tools AS template
ADD --checksum=sha256:083e27f97d6f10e89a19a2e2bbe3b54160f83810216eea4151b23ba24879a481 \
  https://registry.npmjs.org/@backstage/create-app/-/create-app-0.9.5.tgz /tmp/create-app.tgz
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
COPY image/src/plugins/api-docs-module-scalar/public/ packages/app/public/scalar/
ADD --checksum=sha256:72194b8fa788748639be2cc92a1edc5fc53e329911fbf7f5becac2ca253b0ce2 \
  https://registry.npmjs.org/@scalar/api-reference/-/api-reference-1.89.0.tgz /tmp/scalar.tgz
RUN --network=none <<'RUNEOF'
set -eu
tar -xzf /tmp/scalar.tgz -C packages/app/public/scalar --strip-components=3 --exclude='*.map' \
  package/dist/browser/standalone.js package/dist/browser/chunks
RUNEOF

FROM dependencies AS frontend
COPY --from=template /app/packages/app/ packages/app/
COPY image/src/backstage.json image/src/app-config.yaml image/src/tsconfig.json ./
COPY image/src/packages/app/ packages/app/
COPY --parents image/src/./plugins/api-docs-module-scalar image/src/./plugins/app-module-keycloak image/src/./plugins/grouper ./

FROM frontend AS check
COPY --parents image/src/./packages/backend/src image/src/./plugins/*-backend/src ./
RUN --network=none node_modules/.bin/tsc --noEmit && \
    mkdir /server-src && cp -R --parents packages/backend/src plugins/*-backend/src /server-src/

# Optional target for validating the deployed settings against the locked plugins.
# Runtime credentials and volumes are never needed for a schema check.
FROM frontend AS config-check
RUN --network=none --mount=type=bind,source=mounts,target=/settings \
    --mount=type=tmpfs,target=/run/secrets <<'RUNEOF'
set -eu
printf '%s' schema-check > /run/secrets/backstage-oidc
export BACKSTAGE_BASE_URL=https://backstage.poc.localhost:8443 BACKSTAGE_DB=schema-check BACKSTAGE_SESSION=schema-check
export PGHOST=db.example.test GATEWAY_PODS=proxy.example.test OIDC_ISSUER=https://sso.example.test/realms/world
node_modules/.bin/backstage-cli config:check --strict --config app-config.yaml \
  --config /settings/app-config.backend.yaml --config /settings/app-config.integrations.yaml
RUNEOF

FROM frontend AS build
RUN --network=none BACKSTAGE_BASE_URL=http://localhost:3000 pnpm --filter app build

# Select only server workspaces. The app is already compiled, but the app
# backend still resolves app/package.json and the schema in its dist tree.
FROM runtime AS server
WORKDIR /app
ENV NODE_ENV=production NODE_OPTIONS=--no-node-snapshot
COPY --chmod=0444 image/src/package.json ./
COPY --parents --chmod=u=rwX,go=rX image/src/./packages/*/package.json image/src/./plugins/*/package.json ./
RUN --mount=type=bind,from=dependencies,source=/usr/local/bin/pnpm,target=/usr/local/bin/pnpm \
    --mount=type=bind,source=image/src/pnpm-workspace.yaml,target=/app/pnpm-workspace.yaml \
    --mount=type=bind,source=image/src/pnpm-lock.yaml,target=/app/pnpm-lock.yaml \
    --mount=type=cache,id=backstage-pnpm-${TARGETARCH},target=/pnpm/store \
    --mount=type=cache,id=backstage-metadata,target=/root/.cache/pnpm \
    --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem <<'RUNEOF'
set -eu
pnpm --filter backend --filter '@portal/*-backend' --config.node-linker=isolated \
  install --store-dir /pnpm/store --prod --prefer-offline --frozen-lockfile --ignore-scripts
test ! -d packages/app/node_modules/@blueprintjs/core
test ! -d node_modules/@blueprintjs/core
test -e node_modules/app || ln -s ../packages/app node_modules/app
test -e node_modules/backend || ln -s ../packages/backend node_modules/backend
node -e "require.resolve('backend/package.json'); require.resolve('app/package.json')"
RUNEOF

# Assemble files separately. On fuse-overlayfs, each extra runtime layer over
# node_modules incurs another full directory comparison when exporting.
FROM scratch AS assets
COPY --from=tini /tini /usr/local/bin/tini
COPY image/src/backstage.json image/src/app-config.yaml /app/
COPY --from=check /server-src/ /app/
COPY image/src/plugins/api-test-backend/api-catalog.mjs /app/plugins/api-test-backend/
# Keep source maps in the build stage for debugging, outside the public assets.
COPY --from=build --exclude=**/*.map /app/packages/app/dist /app/packages/app/dist
COPY --from=catalog /app/examples/api/ /app/examples/api/

FROM server
COPY --link --from=assets --chmod=u=rwX,go=rX / /
USER 1000:1000
ENTRYPOINT ["/usr/local/bin/tini", "-s", "-v", "-g", "--"]
CMD ["sh", "-ec", "node plugins/api-test-backend/api-catalog.mjs && exec node packages/backend/src/index.ts --config app-config.yaml --config /run/configmaps/backstage/app-config.backend.yaml --config /run/configmaps/backstage/app-config.integrations.yaml"]
