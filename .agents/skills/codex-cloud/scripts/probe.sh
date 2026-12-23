#!/usr/bin/env bash
# Inspect the selected environment without pulling images or starting containers.
set -u
cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")/../../../.." || exit 1
printf 'kernel=%s arch=%s uid=%s pid1=%s\n' "$(uname -r)" "$(uname -m)" "$(id -u)" "$(cat /proc/1/comm)"
df -h .
df -i .
for metric in memory.current memory.max memory.events; do
  if [[ -r /sys/fs/cgroup/$metric ]]; then
    echo "$metric"
    cat "/sys/fs/cgroup/$metric"
  fi
done
curl -V | grep '^Features:' || echo 'Check curl HTTP2/HTTP3 support'
ca=${CODEX_BUILD_CA:-/etc/ssl/certs/ca-certificates.crt}
test -s "$ca" || echo "CA file missing or empty: $ca"
for name in docker python3 jq flock tar sha256sum getent; do
  command -v "$name" || printf '%s missing\n' "$name"
done
for path in /sys/fs/cgroup /dev/kvm; do
  if [[ ! -e $path ]]; then
    echo "$path missing"
  elif [[ -w $path ]]; then
    echo "$path writable"
  else
    echo "$path not writable"
  fi
done
if [[ -c /dev/fuse ]]; then
  echo 'Current shell sees /dev/fuse'
else
  echo 'Current shell cannot see /dev/fuse. In Codex, retry test -c /dev/fuse with sandbox_permissions=require_escalated.'
  echo 'If the device is present, use the same execution option for the original POC_PROVIDER=codex-cloud start command.'
fi
if [[ -f /sys/fs/cgroup/cgroup.controllers ]]; then
  echo "cgroup v2 controllers: $(cat /sys/fs/cgroup/cgroup.controllers)"
fi
for file in /etc/subuid /etc/subgid; do
  if [[ -r $file ]]; then
    awk -F: -v user="$(id -un)" -v uid="$(id -u)" -v file="$file" \
      '$1 == user || $1 == uid { n += $3 } END { print file, "local entries, mapped IDs:", n+0 }' "$file"
  fi
done
if command -v docker >/dev/null; then
  # Match the launcher even when the caller selected a different Docker context.
  unset DOCKER_CONTEXT DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH
  export DOCKER_HOST=unix:///var/run/docker.sock
  docker info --format 'storage={{.Driver}} cgroup={{.CgroupDriver}} version={{.CgroupVersion}} security={{.SecurityOptions}}' ||
    echo 'Docker daemon unavailable'
  engine="envoygateway-cloud-$(printf '%s' "$PWD" | sha256sum | cut -c1-12)"
  volume="$engine-k3s-data-v5"
  echo "Expected k3s node=$engine-k3s data=$volume"
  docker ps -a --filter name="$engine-k3s" --format '{{.Names}} {{.Status}} {{.Ports}}'
  if [[ $(docker container inspect -f '{{.State.Running}}' "$engine-k3s" 2>/dev/null) == true ]]; then
    docker exec "$engine-k3s" sh -c '
      if [ -c /dev/fuse ]; then echo "Node sees /dev/fuse"; else echo "Node cannot see /dev/fuse"; fi
      k3s ctr plugins ls | grep -E "snapshotter.*fuse-overlayfs" || echo "No fuse-overlayfs plugin status"
    '
  fi
  docker volume ls -q --filter "name=^$volume$"
  if command -v ss >/dev/null; then
    ss -H -lntu '( sport = :8443 or sport = :19000 or sport = :19001 )'
  fi
fi
python3 -c 'import yaml; print("PyYAML", yaml.__version__)'
