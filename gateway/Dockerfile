# syntax=docker.io/docker/dockerfile:1.29.0@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183

ARG GATEWAY_DIGEST=sha256:2a44052a88f02ae07e693543b19f88a8b800e6487433b9ec63d3eefff05cf9fd
ARG ENVOY_VERSION=1.40.2
ARG ENVOY_DIGEST=sha256:09ca6f2140a61ad8df11779a4a30d52b48433d444466328494f9188c9c35eded
ARG ALMA_DIGEST=sha256:37494fde965664316a6ce8579baec3bd9830ce150278ac1d39a94a06fbd35243
FROM scratch AS tini-amd64
ADD --chmod=0555 --checksum=sha256:93dcc18adc78c65a028a84799ecf8ad40c936fdfc5f2a57b1acda5a8117fa82c \
  https://github.com/krallin/tini/releases/download/v0.19.0/tini-amd64 /tmp/tini

FROM scratch AS tini-arm64
ADD --chmod=0555 --checksum=sha256:07952557df20bfd2a95f9bef198b445e006171969499a1d361bd9e6f8e5e0e81 \
  https://github.com/krallin/tini/releases/download/v0.19.0/tini-arm64 /tmp/tini

FROM tini-${TARGETARCH} AS tini

FROM docker.io/envoyproxy/gateway:v1.10.1@${GATEWAY_DIGEST} AS gateway
FROM docker.io/envoyproxy/envoy:distroless-v${ENVOY_VERSION}@${ENVOY_DIGEST} AS proxy
FROM docker.io/almalinux/10-minimal:10.3@${ALMA_DIGEST} AS runtime
ENV LANG=C LC_CTYPE=C.UTF8 LC_COLLATE=C TZ=:/etc/localtime

COPY --from=tini --chown=0:0 --chmod=0555 /tmp/tini /sbin/tini

ARG ENVOY_VERSION
RUN --network=none <<'RUNEOF'
set -eu
printf '%s\n' 'gateway:x:10001:' >>/etc/group
printf '%s\n' 'gateway:x:10001:10001:Envoy Gateway:/home/gateway:/sbin/nologin' >>/etc/passwd
install -d -m 0755 /home/gateway /usr/local/share/lua/5.1
ln -s "/usr/local/share/envoy-gateway/envoy-versions/${ENVOY_VERSION}/bin/envoy" /usr/local/bin/envoy
ln -s /resources/certs/envoy-gateway /certs
ln -s /etc/pki/tls/certs/ca-bundle.crt /etc/ssl/certs/ca-certificates.crt
RUNEOF
COPY --from=gateway --chown=0:0 /usr/local/bin/envoy-gateway /usr/local/bin/
COPY --from=proxy --chown=0:0 /usr/local/bin/envoy /usr/local/share/envoy-gateway/envoy-versions/${ENVOY_VERSION}/bin/envoy
COPY --chmod=0555 start.sh /usr/local/bin/start-gateway
ADD --chmod=0444 --checksum=sha256:b13df59b32c77db3bec7a1619280ea77ee5014e715ccffaa4876d857e3e9ab87 \
  https://raw.githubusercontent.com/rxi/json.lua/v0.1.2/json.lua /usr/local/share/lua/5.1/json.lua

USER 10001:10001
RUN --network=none test -r /usr/local/share/lua/5.1/json.lua
ENTRYPOINT ["/sbin/tini", "-s", "-v", "-g", "--", "/usr/local/bin/start-gateway"]
