# syntax=docker.io/docker/dockerfile:1.29.0@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183

ARG CONFIG_CLI_DIGEST=sha256:1fafe0823820981c5d33d0e7682a27a817f4a178ab6933387a5c2fca366f92f2
ARG KEYCLOAK_VERSION=26.8.4
ARG KEYCLOAK_DIGEST=sha256:787cf57bff6f1b363a17e15bb87e08b9807159c67c22dc643cf794b740157504
ARG ALMA_DIGEST=sha256:37494fde965664316a6ce8579baec3bd9830ce150278ac1d39a94a06fbd35243
FROM scratch AS tini-amd64
ADD --chmod=0555 --checksum=sha256:93dcc18adc78c65a028a84799ecf8ad40c936fdfc5f2a57b1acda5a8117fa82c \
  https://github.com/krallin/tini/releases/download/v0.19.0/tini-amd64 /tini

FROM scratch AS tini-arm64
ADD --chmod=0555 --checksum=sha256:07952557df20bfd2a95f9bef198b445e006171969499a1d361bd9e6f8e5e0e81 \
  https://github.com/krallin/tini/releases/download/v0.19.0/tini-arm64 /tini

FROM tini-${TARGETARCH} AS tini

FROM docker.io/adorsys/keycloak-config-cli:6.6.0-26.8.1@${CONFIG_CLI_DIGEST} AS config-cli
FROM quay.io/keycloak/keycloak:${KEYCLOAK_VERSION}@${KEYCLOAK_DIGEST} AS distribution
FROM docker.io/almalinux/10-minimal:10.3@${ALMA_DIGEST} AS base

FROM scratch AS ldap-source
ARG KEYCLOAK_VERSION
ADD --checksum=sha256:fda0b4bd72848c91e37f9fde428203d597cc5c8d41059dc96cb6fa86b2943fe6 \
  https://repo.maven.apache.org/maven2/org/keycloak/keycloak-ldap-federation/${KEYCLOAK_VERSION}/keycloak-ldap-federation-${KEYCLOAK_VERSION}-sources.jar /ldap-sources.jar

FROM base AS provider-tools
ARG TARGETARCH
RUN --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem \
    --mount=type=cache,id=el10-microdnf-${TARGETARCH},target=/var/cache/dnf,sharing=locked <<'RUNEOF'
set -eu
microdnf -y --setopt=cachedir=/var/cache/dnf --setopt=install_weak_deps=0 install \
  java-21-openjdk-devel patch
RUNEOF

# Keycloak only handles objectGUID as an AD binary key. Patch the existing
# provider before Quarkus augmentation, without adding a second LDAP provider.
FROM provider-tools AS ldap-build
ARG KEYCLOAK_VERSION
RUN --network=none \
    --mount=type=bind,from=distribution,source=/opt/keycloak/lib/lib,target=/keycloak-lib \
    --mount=type=bind,from=ldap-source,target=/upstream \
    --mount=type=bind,source=ldap,target=/src <<'RUNEOF'
set -eu
jar_name=org.keycloak.keycloak-ldap-federation-$KEYCLOAK_VERSION.jar
package=org/keycloak/storage/ldap
cp="/keycloak-lib/main/*:/keycloak-lib/boot/*"
set -- "$package/LDAPConfig.java" "$package/LDAPStorageProvider.java" "$package/LDAPStorageProviderFactory.java" \
  "$package/idm/store/ldap/LDAPUtil.java" "$package/mappers/membership/group/GroupLDAPStorageMapper.java"
jar xf /upstream/ldap-sources.jar "$@"
patch --batch --forward --fuzz=0 -p1 < /src/consistency-guid.patch
mkdir classes /out
javac --release 17 -encoding UTF-8 -proc:none -implicit:none -cp "$cp" -d classes "$@"
cp "/keycloak-lib/main/$jar_name" /out/
jar --update --file "/out/$jar_name" --date=2000-01-01T00:00:00Z -C classes .
java -ea -cp "/out/$jar_name:$cp" /src/CheckAdGuid.java
java -ea -cp "/out/$jar_name:$cp" /src/CheckAdGroups.java
RUNEOF

FROM provider-tools AS oidc-build
RUN --network=none \
    --mount=type=bind,from=distribution,source=/opt/keycloak/lib/lib,target=/keycloak-lib \
    --mount=type=bind,source=oidc,target=/src <<'RUNEOF'
set -eu
cp="/keycloak-lib/main/*:/keycloak-lib/boot/*"
mkdir classes
javac --release 17 -encoding UTF-8 -proc:none -cp "$cp" -d classes /src/DirectoryFullNameMapper.java
jar --create --file /directory-name.jar --date=2000-01-01T00:00:00Z -C classes . -C /src META-INF
java -ea -cp "/directory-name.jar:$cp" /src/CheckDirectoryFullName.java
RUNEOF

FROM base AS runtime
ARG TARGETARCH
ENV LANG=C LC_CTYPE=C.UTF8 LC_COLLATE=C TZ=:/etc/localtime

RUN --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem \
    --mount=type=cache,id=el10-microdnf-${TARGETARCH},target=/var/cache/dnf,sharing=locked <<'RUNEOF'
set -eu
microdnf -y --setopt=cachedir=/var/cache/dnf \
  --setopt=install_weak_deps=0 install java-25-openjdk-headless
RUNEOF
RUN --network=none printf '%s\n' 'keycloak:x:1000:0:Keycloak:/opt/keycloak:/sbin/nologin' >>/etc/passwd

ENV HOME=/opt/keycloak

ENV KC_RUN_IN_CONTAINER=true KC_CACHE=local
ENV KC_HEALTH_ENABLED=true KC_METRICS_ENABLED=true KC_HOSTNAME_DEBUG=true
ENV KC_DB_CONNECT_TIMEOUT=2s KC_DB_POOL_MIN_SIZE=0 KC_DB_POOL_INITIAL_SIZE=0
ENV QUARKUS_DATASOURCE_JDBC_IDLE_REMOVAL_INTERVAL=55s

FROM runtime AS build

COPY --from=distribution --chown=0:0 /opt/keycloak /opt/keycloak
COPY --from=ldap-build /out/ /opt/keycloak/lib/lib/main/
COPY ldap/consistency-guid.patch /opt/keycloak/consistency-guid.patch
COPY --from=config-cli /app/keycloak-config-cli.jar /opt/keycloak/bin/keycloak-config-cli.jar
ARG RESTRICT_CLIENT_RELEASE=https://github.com/sventorben/keycloak-restrict-client-auth/releases/download/v26.2.0
ADD --chmod=0444 --checksum=sha256:940cab0547afb30f1e41446c927207482f9f213d180ad99f18d8ab636c6171a3 \
  ${RESTRICT_CLIENT_RELEASE}/keycloak-restrict-client-auth.jar \
  /opt/keycloak/providers/keycloak-restrict-client-auth.jar
COPY --from=oidc-build /directory-name.jar /opt/keycloak/providers/

RUN --network=none <<'RUNEOF'
set -eu
/opt/keycloak/bin/kc.sh build \
  --db=postgres \
  --tracing-enabled=true \
  --tracing-sampler-type=parentbased_traceidratio \
  --telemetry-logs-enabled=true \
  --vault=file \
  --feature-fips=disabled \
  --feature-stateless=enabled \
  --feature-http-optimized-serializers=enabled \
  --feature-opentelemetry-logs=enabled \
  --feature-spiffe=enabled \
  --feature-authzen=enabled \
  --feature-cimd=enabled \
  --feature-resource-indicators=enabled \
  --feature-declarative-ui=enabled \
  --feature-client-admin-api=v2 \
  --feature-identity-brokering-api=v2 \
  --feature-parameterized-scopes=v1 \
  \
  --feature-twitter-broker=disabled \
;

/opt/keycloak/bin/kc.sh show-config

chmod -R a+rX,go-w /opt/keycloak
RUNEOF

FROM runtime

COPY --from=tini /tini /sbin/tini
COPY --from=build --chown=0:0 /opt/keycloak /opt/keycloak

# Match the client roles in the world realm and bootstrap/tool_clients.py.
ENV KC_SPI_RESTRICT_CLIENT_AUTH_ACCESS_PROVIDER__CLIENT_ROLE__CLIENT_ROLE_NAME=signin

USER 1000:0
WORKDIR /opt/keycloak

ENTRYPOINT ["/sbin/tini", "-s", "-v", "-g", "--", "/opt/keycloak/bin/kc.sh"]
