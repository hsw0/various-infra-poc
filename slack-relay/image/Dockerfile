# syntax=docker.io/docker/dockerfile:1.29.0@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183

ARG GO_DIGEST=sha256:d545147393d9f53226bb60624f0f53a6173493c9d3eb456ec800e15b9152036e
FROM scratch AS tini-amd64
ADD --chmod=0555 --checksum=sha256:93dcc18adc78c65a028a84799ecf8ad40c936fdfc5f2a57b1acda5a8117fa82c \
  https://github.com/krallin/tini/releases/download/v0.19.0/tini-amd64 /tini

FROM scratch AS tini-arm64
ADD --chmod=0555 --checksum=sha256:07952557df20bfd2a95f9bef198b445e006171969499a1d361bd9e6f8e5e0e81 \
  https://github.com/krallin/tini/releases/download/v0.19.0/tini-arm64 /tini

FROM tini-${TARGETARCH} AS tini

FROM docker.io/library/golang:1.27.5-bookworm@${GO_DIGEST} AS build
ENV LANG=C LC_CTYPE=C.UTF8 LC_COLLATE=C TZ=:/etc/localtime

WORKDIR /src
COPY src/go.mod src/go.sum ./
RUN go mod download
RUN --network=none --mount=type=bind,source=src,target=/src \
    --mount=type=tmpfs,target=/go-cache \
  export CGO_ENABLED=0 GOMAXPROCS=4 GOCACHE=/go-cache && \
  go test -trimpath ./... && \
  go build -trimpath -o /relay .

FROM docker.io/almalinux/10-minimal:10.3@sha256:37494fde965664316a6ce8579baec3bd9830ce150278ac1d39a94a06fbd35243
ENV LANG=C LC_CTYPE=C.UTF8 LC_COLLATE=C TZ=:/etc/localtime
COPY --from=build /relay /usr/local/bin/relay
USER 65534:65534
COPY --from=tini /tini /usr/local/bin/tini
ENTRYPOINT ["/usr/local/bin/tini", "-s", "-v", "-g", "--", "/usr/local/bin/relay"]
