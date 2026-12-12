#!/bin/sh
set -eu
umask 077
envoy-gateway version
envoy --version
# Host writes SDS JSON files alongside the Envoy client certificates.
mkdir -p /run/eg/config/certs
cp -R /resources/certs/envoy /run/eg/config/certs/
exec envoy-gateway server --config-path /run/configmaps/config.yaml
