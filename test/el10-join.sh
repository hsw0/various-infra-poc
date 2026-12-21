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
# /etc/krb5.keytab points here, as in the Toolbox join script. adcli needs
# the destination path to create the file under the container's overlay.
keytab=/var/lib/poc/toolbox/krb5.keytab
args=(-D "$domain" -S "$dc" -K "$keytab")
runtime=$(mktemp -d)
trap '
  if [[ -n ${sssd_pid:-} ]]; then
    kill "$sssd_pid" 2>/dev/null || true
    wait "$sssd_pid" || true
  fi
  rm -rf "$runtime"
' EXIT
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

chown root:sssd "$keytab"
chmod 0640 "$keytab"
authselect select sssd --force >/dev/null
install -g sssd -m 0640 "$(dirname "$0")/sssd.conf" /etc/sssd/sssd.conf
printf '\nad_hostname = %s\n' "$fqdn" >>/etc/sssd/sssd.conf
env -u KRB5CCNAME sssd -i --logger=stderr -d 1 &
sssd_pid=$!
for ((attempt = 1; attempt <= 12; attempt++)); do
  kill -0 "$sssd_pid"
  if id alice@directory.poc.test 2>/dev/null; then exit 0; fi
  sleep 2
done
echo "SSSD did not resolve the test user" >&2
exit 1
