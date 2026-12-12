#!/usr/bin/env bash
# Inspect the selected environment without pulling images or starting containers.
set -u
printf 'kernel=%s arch=%s uid=%s pid1=%s\n' "$(uname -r)" "$(uname -m)" "$(id -u)" "$(cat /proc/1/comm)"
df -h .
for name in docker podman runsc crun newuidmap newgidmap; do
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
  docker info --format 'driver={{.CgroupDriver}} version={{.CgroupVersion}} security={{.SecurityOptions}}' \
    || echo 'Docker daemon unavailable'
fi
if command -v podman >/dev/null; then podman --version; fi
if command -v runsc >/dev/null; then runsc --version; fi
