#!/bin/sh
set -eu
base=DC=directory,DC=poc,DC=test
people=OU=Users,OU=World,$base
service_sid() {
  account=$(samba-tool user show "$1" --attributes=objectSid)
  printf '%s\n' "$account" | awk '/^objectSid: S-1-/ { print $2; found=1 } END { exit !found }'
}
grant() {
  if ! printf '%s\n' "$2" | grep -Fq "$3"; then
    samba-tool dsacl set --objectdn="$1" --sddl="$3" >/dev/null
  fi
}

grouper_sid=$(service_sid svc_grouper)
keycloak_sid=$(service_sid svc_keycloak)
people_acl=$(samba-tool dsacl get --objectdn="$people")
user_class=bf967aba-0de6-11d0-a285-00aa003049e2

# ad.sh removes Authenticated Users from Pre-Windows 2000 Compatible Access.
# Keycloak's AD mapper treats a missing userAccountControl as an enabled account.
account_control=bf967a68-0de6-11d0-a285-00aa003049e2
grant "$people" "$people_acl" "(OA;CINPIO;RP;$account_control;$user_class;$keycloak_sid)"
job_family=bf967931-0de6-11d0-a285-00aa003049e2
member_of=bf967991-0de6-11d0-a285-00aa003049e2
for attribute in "$job_family" "$member_of"; do
  grant "$people" "$people_acl" "(OA;CIIO;RP;$attribute;$user_class;$grouper_sid)"
done

# The key material is only available on the domain controller.
spn=HTTP/sso.poc.localhost
umask 077
tempdir=$(mktemp -d /run/secrets/keytabs/.export.XXXXXXXX)
trap 'rm -rf "$tempdir"' EXIT
samba-tool domain exportkeytab "$tempdir/keytab" --principal="$spn@DIRECTORY.POC.TEST" --only-current-keys
chown 1000:0 "$tempdir/keytab"
chmod 400 "$tempdir/keytab"
mv "$tempdir/keytab" /run/secrets/keytabs/keycloak.keytab
