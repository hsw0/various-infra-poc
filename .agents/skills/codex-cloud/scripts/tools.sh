#!/usr/bin/env bash
# Install only into a new, private lab directory on Debian amd64.
set -euo pipefail
umask 077
cd "${LAB:?Set LAB to an empty mktemp directory}"
[[ $PWD != / && $(uname -m) == x86_64 && -z $(ls -A) ]] || exit 1

fetch() {
  curl -fsSL --retry 3 "$1" -o "$2"
  printf '%s  %s\n' "$3" "$2" | sha256sum -c -
}

fetch https://github.com/mgoltzsche/podman-static/releases/download/v6.2.1/podman-linux-amd64.tar.gz podman.tgz \
  e95435d3ad37be41ec00a6b10ea5063563c9f8b485da47fbb1cbc21eb102464f
fetch https://github.com/google/gvisor/releases/download/release-20261207.4/gvisor-x86_64.tar.bz2 gvisor.tar.bz2 \
  f157f9b3e4d3697e66fa94fec803355471de95640a7588a4657b300a8bd89556
fetch https://deb.debian.org/debian/pool/main/e/erofs-utils/erofs-utils_1.8.6-1_amd64.deb erofs.deb \
  81042b8c0c3eb63699aa7d0763dceedc675a747d9f5cfebf914b4160233f411e
mkdir tools gvisor
tar xzf podman.tgz -C tools --strip-components=1
tar xjf gvisor.tar.bz2 -C gvisor
dpkg-deb -x erofs.deb tools
tools/usr/local/bin/podman --version
tools/usr/bin/mkfs.erofs -V
find gvisor -name runsc -type f -exec {} --version \;
