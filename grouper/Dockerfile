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
ADD --checksum=sha256:709f378c05756280939ce50fc1b1f1a53bb8e1899dc1b249f21f12703640b48b \
  https://repo.maven.apache.org/maven2/com/zaxxer/HikariCP/6.3.3/HikariCP-6.3.3.jar /HikariCP.jar
# Grouper 7.10.1 bundles Byte Buddy 1.12.18, which cannot read Java 21 classes.
ADD --checksum=sha256:7472e3961992c12a9fd4f6d67c21de4280abe18f292704dd49d7338289f8acf5 \
  https://repo.maven.apache.org/maven2/net/bytebuddy/byte-buddy/1.14.15/byte-buddy-1.14.15.jar /byte-buddy-1.14.15.jar

FROM scratch AS patch-source
ADD --checksum=sha256:ee3ef69f85ac2c74da0f39e25c169ebc0769bf6452a8b434f86c16469752e0dd \
  https://raw.githubusercontent.com/Internet2/grouper/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/loader/db/GrouperLoaderDb.java /GrouperLoaderDb.java
ADD --checksum=sha256:53f32214aae67da59dfca64d0921f0ebe90439108f215177da1016f5791ea88a \
  https://raw.githubusercontent.com/Internet2/grouper/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/scim2Provisioning/GrouperScim2ApiCommands.java /GrouperScim2ApiCommands.java

FROM docker.io/almalinux/10-minimal:10.3@${ALMA_DIGEST} AS base

FROM base AS patch-build
ARG TARGETARCH
RUN --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem \
    --mount=type=cache,id=el10-microdnf-${TARGETARCH},target=/var/cache/dnf,sharing=locked <<'RUNEOF'
set -eu
microdnf -y --setopt=cachedir=/var/cache/dnf --setopt=install_weak_deps=0 install \
  java-21-openjdk-devel patch
RUNEOF
COPY --from=patch-source / /src/
COPY src/java/ /src/
RUN --network=none \
    --mount=type=bind,from=deps,target=/deps \
    --mount=type=bind,from=distribution,source=/opt/grouper/grouperWebapp/WEB-INF/lib,target=/grouper-lib \
    --mount=type=bind,source=src/patches,target=/patches <<'RUNEOF'
set -e
patch --batch --fuzz=0 /src/GrouperScim2ApiCommands.java /patches/scim-provider-compatibility.patch
tr -d '\r' </src/GrouperLoaderDb.java >/src/loader.lf
patch --batch --fuzz=0 -o /src/GrouperLoaderDb.java /src/loader.lf /patches/loader-datasource.patch
javac --release 21 -cp '/deps/*:/grouper-lib/*' -d /classes /src/*.java
RUNEOF

FROM distribution AS prepared
ENV LANG=C LC_CTYPE=C.UTF8 LC_COLLATE=C TZ=:/etc/localtime
ENV GROUPER_CHOWN_DIRS=false GROUPER_UI_GROUPER_AUTH=false \
  GROUPER_RUN_SHIB_SP=false GROUPER_TOMCAT_HTTP_PORT=8080 GROUPER_TOMCAT_HTTPS_PORT=-1 \
  GROUPER_TOMCAT_AJP_PORT=-1 GROUPER_WEBCLIENT_IS_SSL=true \
  GROUPER_JAVA_HOME=/usr/lib/jvm/java-21-openjdk

RUN --network=none --mount=type=bind,source=src,target=/build \
    --mount=type=bind,from=deps,target=/deps \
    --mount=type=bind,from=patch-build,source=/classes,target=/compiled <<'RUNEOF'
set -e
webinf=/opt/grouper/grouperWebapp/WEB-INF
cp -r /compiled/. "$webinf/classes/"
rm "$webinf/lib/byte-buddy-1.12.18.jar"
install -m 644 /deps/*.jar "$webinf/lib/"
cp -r /build/rootfs/opt/. /opt/
install -m 755 /build/grouperScriptHooks.sh /usr/local/bin/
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
  JAVA_HOME=/usr/lib/jvm/java-21-openjdk GROUPER_HOME=/opt/grouper/grouperWebapp/WEB-INF
RUN --mount=type=secret,id=build_ca,target=/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem \
    --mount=type=cache,id=el10-microdnf-${TARGETARCH},target=/var/cache/dnf,sharing=locked <<'RUNEOF'
set -eu
microdnf -y --setopt=cachedir=/var/cache/dnf --setopt=install_weak_deps=0 install java-21-openjdk-headless
printf '%s\n' 'tomcat:x:994:' >>/etc/group
printf '%s\n' 'tomcat:x:996:994:Tomcat:/tmp:/sbin/nologin' >>/etc/passwd
RUNEOF
COPY --from=tini /tini /usr/local/bin/tini
COPY --chmod=0755 src/rootfs/usr/local/bin/ /usr/local/bin/
COPY --from=prepared /opt/ /opt/
USER tomcat
ENTRYPOINT ["/usr/local/bin/tini", "-s", "-v", "-g", "--", "/usr/local/bin/start-tomcat"]
CMD ["ui-ws"]
