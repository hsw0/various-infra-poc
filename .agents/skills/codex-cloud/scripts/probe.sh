#!/usr/bin/env bash
# Inspect the selected environment without pulling images or starting containers.
set -u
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
for ca in "${CODEX_BUILD_CA:-/etc/ssl/certs/ca-certificates.crt}" "${CODEX_PROXY_CERT:-}"; do
  [[ -z $ca ]] || test -s "$ca" || echo "CA file missing or empty: $ca"
done
for name in docker python3 podman runsc crun newuidmap newgidmap; do
  command -v "$name" || printf '%s missing\n' "$name"
done
for path in /sys/fs/cgroup /dev/kvm /dev/fuse; do
  if [[ ! -e $path ]]; then
    echo "$path missing"
  elif [[ -w $path ]]; then
    echo "$path writable"
  else
    echo "$path not writable"
  fi
done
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
  docker compose version || echo 'Docker Compose unavailable'
  docker info --format 'storage={{.Driver}} cgroup={{.CgroupDriver}} version={{.CgroupVersion}} security={{.SecurityOptions}}' ||
    echo 'Docker daemon unavailable'
  engine="envoygateway-cloud-$(printf '%s' "$PWD" | sha256sum | cut -c1-12)"
  data=${CODEX_CLOUD_DATA_VOLUME:-$engine-data}
  echo "Expected outer container=$engine data=$data"
  docker ps -a --filter name=envoygateway-cloud- --format '{{.Names}} {{.Status}} {{.Ports}}'
  docker volume ls -q --filter "name=^$data$"
  if command -v ss >/dev/null; then
    ss -H -lntu '( sport = :6443 or sport = :8443 or sport = :19000 or sport = :19001 )'
  fi
fi
if command -v podman >/dev/null; then podman --version; fi
if command -v runsc >/dev/null; then runsc --version; fi
