#!/bin/sh
set -eu

test -c /dev/fuse
for map_file in /proc/self/uid_map /proc/self/gid_map; do
    awk '
        $1 == 1 && $3 == 999 { first=1 }
        $1 == 1000 && $2 == 1000 && $3 == 1 { shared=1 }
        $1 == 1001 && $3 == 64536 { last=1 }
        END { exit !(first && shared && last) }
    ' "$map_file" || { echo "Unsupported Codex Cloud ID map in $map_file" >&2; exit 1; }
done
for map_file in /etc/subuid /etc/subgid; do
    printf 'rootless:1:999\nrootless:1001:64536\n' > "$map_file"
done
chown rootless:rootless /home/rootless/.local/share/docker
if [ -r /engine/proxy-ca.crt ]; then
    install -m 644 /engine/proxy-ca.crt /usr/local/share/ca-certificates/codex-proxy-ca.crt
    update-ca-certificates
fi

install -d -m 700 -o rootless -g rootless /tmp/codex-rootless
# On fuse-overlayfs, automatic BuildKit GC compares the entire filesystem of
# every cached layer in parallel. The launcher handles low-space builds instead.
printf '%s\n' '{"builder":{"gc":{"enabled":false}}}' > /tmp/codex-rootless/daemon.json
export HOME=/home/rootless XDG_RUNTIME_DIR=/tmp/codex-rootless TINI_SUBREAPER=1
exec su -p -s /bin/sh -c 'exec dockerd-entrypoint.sh dockerd --rootless \
    --config-file /tmp/codex-rootless/daemon.json \
    --host unix:///codex-socket/docker.sock --storage-driver=fuse-overlayfs \
    --exec-root /tmp/codex-rootless/exec --pidfile /tmp/codex-rootless/dockerd.pid' rootless
