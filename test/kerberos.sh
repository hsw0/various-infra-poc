#!/bin/bash
# Isolated clients on the lab network. Neither gets a service account or application mounts.
set -euo pipefail
cd "$(dirname "$0")/.."
kube() { ./poc kubectl -n tests "$@"; }
case ${1:-} in
  join) namespace=toolbox workload=deployment/toolbox ;;
  kdc) namespace=poc-datastore workload=statefulset/postgres ;;
  *) echo "Usage: $0 {join|kdc}" >&2; exit 2 ;;
esac
image=$(./poc kubectl -n "$namespace" get "$workload" -o jsonpath='{.spec.template.spec.containers[0].image}')
dns=$(./poc kubectl -n ad get service ad -o jsonpath='{.spec.clusterIP}')
label=el10$(openssl rand -hex 4)
client() { kube exec -i "$label" -- "$@"; }
ou() { ./poc exec -T ad python3 - "$1" "$label" <test/el10-join-ou.py; }
cleanup() {
  status=$?
  if [[ $joined == yes ]]; then ou delete || status=1; fi
  kube delete pod "$label" --ignore-not-found --timeout=60s >/dev/null || status=1
  if [[ -n $scratch ]]; then rm -rf -- "$scratch"; fi
  exit "$status"
}
joined=no
scratch=
jq -n --arg name "$label" --arg image "$image" --arg ip "$dns" '{
  apiVersion:"v1",kind:"Pod",metadata:{name:$name},
  spec:{automountServiceAccountToken:false,restartPolicy:"Never",terminationGracePeriodSeconds:1,
    dnsPolicy:"None",dnsConfig:{nameservers:[$ip],searches:["directory.poc.test"]},
    hostAliases:[{ip:$ip,hostnames:["dc.directory.poc.test"]}],
    containers:[{name:"client",image:$image,imagePullPolicy:"Never",command:["sleep","infinity"]}]}
}' | kube create -f -
trap cleanup EXIT
kube wait --for=condition=Ready "pod/$label" --timeout=90s
if [[ $1 == join ]]; then
  tar -C test -cf - el10-join.sh sssd.conf | client tar -C /tmp -xf -
  client install -d /var/lib/poc/toolbox /var/lib/sss
  # The monitor runs as root without DAC_OVERRIDE after starting its children.
  client install -d -o root -g root -m 0755 /run/sssd
  client cp -a /usr/share/sss-empty/. /var/lib/sss/
  client install -d -m 0770 -o sssd -g sssd /var/log/sssd
  password=$(ou create)
  joined=yes
  client bash /tmp/el10-join.sh "$label" <<<"$password"
else
  scratch=$(mktemp -d)
  # shellcheck disable=SC2046
  cc -Wall -Wextra test/kdc-enctypes.c -o "$scratch/kdc-test" $(krb5-config --cflags --libs krb5)
  tar -cf - -C test krb5-test.conf -C "$scratch" kdc-test | client tar -C /tmp -xf -
  for enctype in aes128 aes256 rc4; do
    awk '$1 == "admin@example.org" {print "admin", $2}' .local/demo-accounts |
      client env KRB5_CONFIG=/tmp/krb5-test.conf /tmp/kdc-test "$enctype"
  done
fi
