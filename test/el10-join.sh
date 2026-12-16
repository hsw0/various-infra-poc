#!/bin/bash
# Run in a fresh EL10 test container, with the join password on stdin.
set -eu
label=$1
[[ $label =~ ^el10[0-9a-f]{8}$ ]]
test ! -e /etc/krb5.keytab
domain=directory.poc.test
realm=DIRECTORY.POC.TEST
fqdn=$label.$domain
dc=dc.$domain
principal=${label^^}\$@$realm
args=(-D "$domain" -S "$dc")
runtime=$(mktemp -d)
trap 'rm -rf "$runtime"' EXIT
export KRB5CCNAME=FILE:$runtime/ccache
export LC_ALL=C
adcli join "${args[@]}" -H "$fqdn" --os-name=AlmaLinux --domain-ou="OU=$label,DC=directory,DC=poc,DC=test" \
  -U "join-$label" --stdin-password

current_kvno() {
  kinit -k "$principal" || return 1
  kvno -k /etc/krb5.keytab "host/$fqdn@$realm" >"$runtime/kvno" || return 1
  awk '/kvno =/ && /keytab entry valid$/ {print $4+0}' "$runtime/kvno"
  kdestroy
}
adcli testjoin "${args[@]}"
before=$(current_kvno)
test "$before" -gt 0
adcli update "${args[@]}" -H "$fqdn" --computer-password-lifetime=0
adcli testjoin "${args[@]}"
after=$(current_kvno)
test "$after" -gt "$before"
printf 'Host service ticket decrypted with keytab before and after rotation, KVNO %s -> %s\n' "$before" "$after"

authselect select sssd --force >/dev/null
install -m 600 "$(dirname "$0")/sssd.conf" /etc/sssd/sssd.conf
printf '\nad_hostname = %s\n' "$fqdn" >>/etc/sssd/sssd.conf
sssd -D
for ((attempt = 1; attempt <= 12; attempt++)); do
  if id alice@directory.poc.test; then exit 0; fi
  sleep 2
done
exit 1
