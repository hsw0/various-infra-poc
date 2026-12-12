#!/usr/bin/env bash
# Usage from the skill directory: LAB=/absolute/private/dir bash scripts/lab.sh start
set -euo pipefail
umask 077
skill=$(cd "$(dirname "$0")/.." && pwd)
cd "${LAB:?Set LAB to the directory prepared by tools.sh}"
[[ -O . && $(stat -c %a .) == 700 && $PWD =~ ^/[a-zA-Z0-9_./-]+$ && -x tools/usr/local/bin/podman ]] || exit 1
base=$PWD/tools/usr/local
export HOME=$PWD/home XDG_RUNTIME_DIR=$PWD/run XDG_CONFIG_HOME=$PWD/home/.config XDG_DATA_HOME=$PWD/home/.local/share
export PATH=$base/bin:$PATH CONTAINERS_CONF=$PWD/containers.conf
mkdir -p "$XDG_RUNTIME_DIR" "$XDG_CONFIG_HOME/containers"
install -m600 tools/etc/containers/policy.json "$XDG_CONFIG_HOME/containers/policy.json"
printf '%s\n' '[engine]' "helper_binaries_dir=[\"$base/lib/podman\",\"$base/libexec/podman\",\"$base/bin\"]" \
  "conmon_path=[\"$base/lib/podman/conmon\"]" 'runtime="crun"' 'cgroup_manager="cgroupfs"' 'events_logger="file"' \
  '[engine.runtimes]' "crun=[\"$base/bin/crun\"]" > "$CONTAINERS_CONF"

pod() {
  "$base/bin/podman" --root="$PWD/storage" --runroot="$PWD/run/store" --storage-driver=vfs \
    --storage-opt ignore_chown_errors=true "$@"
}
sandbox() {
  pod --runtime="$PWD/gvisor/runsc" --runtime-flag=platform=systrap --runtime-flag=ignore-cgroups \
    --runtime-flag=in-sandbox-cgroup=v2 --runtime-flag=network=sandbox "$@"
}
prepare() {
  test -f src/toolbox/bootstrap.service
  test -s kcp.tar
  mkdir -p dirs/{resources,idp,client,poc/bootstrap,var/lib/kcp} input
  cp -R src/bootstrap src/config "$skill/units" input/
  chmod -R a+rX input
  tar xf toolbox.tar layer.tar
  tar rf layer.tar --owner=0 --group=0 --mode=0755 -C dirs resources idp client poc/bootstrap var/lib/kcp
  tools/usr/bin/mkfs.erofs --quiet --tar=f toolbox.erofs < layer.tar
  pod load -i toolbox.tar
  pod load -i kcp.tar
  if [[ -f kcp-tag ]]; then pod tag "$(cat kcp-tag)" localhost/kcp:probe; fi
}
start() {
  test -s toolbox.erofs
  pod network create --ignore --internal volnet
  pod network create --ignore --internal --subnet=10.91.0.0/24 --route=0.0.0.0/0,10.91.0.1 vt-route
  pod run --http-proxy=false -d --name svkcp --user=0:0 --cap-drop=all --security-opt=no-new-privileges \
    --network=volnet --network=vt-route --network-alias=kcp.poc.svc.cluster.local \
    --sysctl net.ipv4.ip_unprivileged_port_start=443 --read-only --tmpfs=/tmp --tmpfs=/run \
    -e GOMAXPROCS=2 -e GOMEMLIMIT=1GiB -v vt-state:/var/lib/kcp --entrypoint /kcp --pull=never \
    localhost/kcp:probe start --bind-address=0.0.0.0 --secure-port=443 \
    --shard-external-url=https://localhost:6443 --root-directory=/var/lib/kcp
  local opts=() key unit
  for key in gateway-keys idp-keys client-keys rls-keys; do
    opts+=(-v "sv-$key:/run/exchange/$key:bind,nosuid,nodev,noexec")
  done
  for unit in volume-restore.service volume-publish.service; do
    opts+=(-v "$PWD/input/units/$unit:/run/systemd/system/$unit:ro,bind,nodev,nosuid,noexec")
  done
  sandbox run --http-proxy=false --annotation dev.gvisor.spec.rootfs.type=erofs \
    --annotation "dev.gvisor.spec.rootfs.source=$PWD/toolbox.erofs" \
    --annotation dev.gvisor.spec.rootfs.overlay=memory --no-hosts --no-hostname --name svtb \
    "${opts[@]}" -v vt-state:/run/exchange/kcp-state:bind,nosuid,nodev,noexec,ro \
    --tmpfs /resources:mode=0700 --tmpfs /idp:mode=0700 --tmpfs /client:mode=0700 \
    --tmpfs /var/lib/kcp:mode=0700 --tmpfs /run/secrets:mode=0700 \
    -v "$PWD/input/bootstrap:/poc/bootstrap:ro,bind,nosuid,nodev" \
    -v "$PWD/input/config/kcp:/run/configmaps/kcp:ro,bind,nosuid,nodev" \
    -v "$PWD/input/config/resource:/run/configmaps/resource:ro,bind,nosuid,nodev" \
    -v "$PWD/input/units:/run/systemd/system/bootstrap.service.d:ro,bind,nodev,nosuid,noexec" \
    -e NO_PROXY='*' -e no_proxy='*' -e KUBECONFIG=/run/toolbox/kubeconfig -d --pull=never \
    --network=volnet --systemd=always --read-only --tmpfs /run --tmpfs /tmp --tmpfs /var/log -t \
    localhost/envoygateway-poc-toolbox:0.1.0
}
check() {
  sandbox exec svtb sh -ec '
    test "$(cat /proc/1/comm)" = systemd
    for unit in volume-restore bootstrap volume-publish; do systemctl is-active "$unit.service"; done
    test -s /run/toolbox/kubeconfig
    cmp /client/jwt.pem /run/exchange/client-keys/jwt.pem
    kubectl get httproute -n poc'
  pod run --rm --network none --read-only --cap-drop=all --pull=never \
    -v sv-gateway-keys:/resources:ro -v sv-idp-keys:/idp:ro -v sv-client-keys:/client:ro \
    -v sv-rls-keys:/run/secrets:ro --entrypoint /bin/sh localhost/envoygateway-poc-toolbox:0.1.0 -ec '
      for f in /resources/eg.kubeconfig /resources/certs/envoy/tls.key /client/jwt.pem /idp/idp.p12 /run/secrets/rls/tls.key
      do test -s "$f"; stat -c "%n %u:%g %a" "$f"; done
      openssl pkey -in /client/jwt.pem -check -noout
      openssl x509 -in /run/secrets/rls/tls.crt -noout -checkend 0'
}
case "${1:-check}" in
  prepare) prepare ;;
  start) start ;;
  check) check ;;
  status) pod ps -a; sandbox exec svtb systemctl show volume-restore bootstrap volume-publish -p Id -p Result -p ActiveState ;;
  stop)
    for name in svtb svkcp; do
      if pod container exists "$name"; then
        if [[ $name == svtb ]]; then sandbox stop -t 15 svtb; else pod stop -t 15 svkcp; fi
        pod rm "$name"
      fi
    done
    pod network rm --ignore volnet vt-route ;;
  *) echo "expected prepare, start, status, check or stop" >&2; exit 2 ;;
esac
