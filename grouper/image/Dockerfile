# syntax=docker.io/docker/dockerfile:1.29.0@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183

ARG ALMA_DIGEST=sha256:37494fde965664316a6ce8579baec3bd9830ce150278ac1d39a94a06fbd35243

FROM scratch AS tini-amd64
ADD --chmod=0555 --checksum=sha256:93dcc18adc78c65a028a84799ecf8ad40c936fdfc5f2a57b1acda5a8117fa82c \
  https://github.com/krallin/tini/releases/download/v0.19.0/tini-amd64 /tini

FROM scratch AS tini-arm64
ADD --chmod=0555 --checksum=sha256:07952557df20bfd2a95f9bef198b445e006171969499a1d361bd9e6f8e5e0e81 \
  https://github.com/krallin/tini/releases/download/v0.19.0/tini-arm64 /tini

FROM tini-${TARGETARCH} AS tini

FROM docker.io/i2incommon/grouper:7.10.1@sha256:c98f1c23588250d7d05b8b4a7cea19864782f912b97b4cd03e389d5b04edfc93 AS distribution

FROM scratch AS deps
ADD --checksum=sha256:2be45c641b841e81df87292e181f2c203500c5f0e9a1676f135927387f3cf40b \
  https://repo.maven.apache.org/maven2/com/zaxxer/HikariCP/7.1.0/HikariCP-7.1.0.jar /HikariCP.jar
# Grouper 7.10.1 bundles Byte Buddy 1.12.18, which cannot read Java 21 classes.
ADD --checksum=sha256:bb78cc9d290d13e27e86fe89fb171521516a33c9822a528c0f151bece5790276 \
  https://repo.maven.apache.org/maven2/net/bytebuddy/byte-buddy/1.18.17/byte-buddy-1.18.17.jar /byte-buddy-1.18.17.jar

FROM scratch AS patch-source
ADD --checksum=sha256:2e194957afb8681a24cd25ee460495c68a4a28c8ac722958c537cdd3eed63a27 \
  https://repo.maven.apache.org/maven2/edu/internet2/middleware/grouper/grouper/7.10.1/grouper-7.10.1-sources.jar /grouper-sources.jar

FROM docker.io/almalinux/10-minimal:10.3@${ALMA_DIGEST} AS base

FROM base AS java-build
ARG TARGETARCH
RUN --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem \
    --mount=type=cache,id=el10-microdnf-${TARGETARCH},target=/var/cache/dnf,sharing=locked <<'RUNEOF'
set -eu
microdnf -y --setopt=cachedir=/var/cache/dnf --setopt=install_weak_deps=0 install \
  java-21-openjdk-devel patch
RUNEOF
# Mounting the root of a multi-layer stage requires kernel overlayfs in the
# containerd worker. Copy only the two checksum-verified JARs instead.
COPY --from=deps --chmod=0644 /*.jar /deps/
RUN --network=none \
    --mount=type=bind,from=distribution,source=/opt/grouper/grouperWebapp/WEB-INF/lib,target=/grouper-lib \
    --mount=type=bind,from=patch-source,target=/upstream \
    --mount=type=bind,source=src/java,target=/src/java \
    --mount=type=bind,source=src/patches,target=/src/patches \
    --mount=type=bind,source=src/build-java.sh,target=/src/build-java.sh \
    bash /src/build-java.sh /grouper-lib /deps /upstream /webinf

FROM distribution AS prepared
ENV LANG=C LC_CTYPE=C.UTF8 LC_COLLATE=C TZ=:/etc/localtime
ENV GROUPER_CHOWN_DIRS=false GROUPER_UI_GROUPER_AUTH=false \
  GROUPER_RUN_SHIB_SP=false GROUPER_TOMCAT_HTTP_PORT=8080 GROUPER_TOMCAT_HTTPS_PORT=-1 \
  GROUPER_TOMCAT_AJP_PORT=-1 GROUPER_WEBCLIENT_IS_SSL=true \
  GROUPER_JAVA_HOME=/usr/lib/jvm/java-21-openjdk

COPY --chmod=0755 src/grouperScriptHooks.sh /usr/local/bin/
COPY --from=deps --chmod=0644 /*.jar /opt/grouper/grouperWebapp/WEB-INF/lib/
RUN --network=none <<'RUNEOF'
set -e
webinf=/opt/grouper/grouperWebapp/WEB-INF
rm "$webinf/lib/byte-buddy-1.12.18.jar"
bash -ec '
  . /usr/local/bin/library.sh
  prep_conf
  prep_ui
  prep_ws
  prep_finish
  setupFiles
'
for dir in /opt/tomcat/work /opt/tomcat/temp /opt/tomcat/logs /opt/grouper/instrumentation; do
  rm -rf "$dir"
  ln -s "/tmp/grouper-runtime/${dir##*/}" "$dir"
done
chown -Rh 0:0 /opt/tomcat /opt/grouper /opt/tier-support
chmod -R a+rX,go-w /opt/tomcat /opt/grouper /opt/tier-support
RUNEOF

FROM base
ARG TARGETARCH
ENV LANG=C LC_CTYPE=C.UTF8 LC_COLLATE=C TZ=:/etc/localtime \
  JAVA_HOME=/usr/lib/jvm/java-21-openjdk GROUPER_HOME=/opt/grouper/grouperWebapp/WEB-INF \
  GROUPER_AUTO_DDL_UPTOVERSION=v7.*.*
RUN --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem \
    --mount=type=cache,id=el10-microdnf-${TARGETARCH},target=/var/cache/dnf,sharing=locked <<'RUNEOF'
set -eu
microdnf -y --setopt=cachedir=/var/cache/dnf --setopt=install_weak_deps=0 install java-21-openjdk-headless
printf '%s\n' 'tomcat:x:994:' >>/etc/group
printf '%s\n' 'tomcat:x:996:994:Tomcat:/tmp:/sbin/nologin' >>/etc/passwd
RUNEOF
COPY --from=tini /tini /usr/local/bin/tini
COPY --from=prepared /opt/ /opt/
# Keep the large prepared distribution cached when Java or configuration changes.
COPY --from=java-build /webinf/ ${GROUPER_HOME}/
COPY --chmod=u=rwX,go=rX src/rootfs/opt/ /opt/
COPY --chmod=0755 src/rootfs/usr/local/bin/ /usr/local/bin/
USER 996:994
ENTRYPOINT ["/usr/local/bin/tini", "-s", "-v", "-g", "--", "/usr/local/bin/start-tomcat"]
CMD ["ui-ws"]
