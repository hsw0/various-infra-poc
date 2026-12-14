#!/bin/sh
set -eu
base=DC=directory,DC=poc,DC=test
people=OU=Users,OU=World
# Allow Grouper to read businessCategory on user objects under the people OU.
grouper_account=$(samba-tool user show svc_grouper --attributes=objectSid)
grouper_sid=$(printf '%s\n' "$grouper_account" | awk '/^objectSid: / { print $2 }')
test -n "$grouper_sid"
job_family_ace="(OA;CIIO;RP;bf967931-0de6-11d0-a285-00aa003049e2;bf967aba-0de6-11d0-a285-00aa003049e2;$grouper_sid)"
people_acl=$(samba-tool dsacl get --objectdn="$people,$base")
if ! printf '%s\n' "$people_acl" | grep -Fq "$job_family_ace"; then
  samba-tool dsacl set --objectdn="$people,$base" --sddl="$job_family_ace" >/dev/null
fi

# The key material is only available on the domain controller.
spn=keycloak/dc.directory.poc.test
umask 077
tempdir=$(mktemp -d /run/secrets/keytabs/.export.XXXXXXXX)
trap 'rm -rf "$tempdir"' EXIT
samba-tool domain exportkeytab "$tempdir/keytab" --principal="$spn@DIRECTORY.POC.TEST" --only-current-keys
chown 1000:0 "$tempdir/keytab"
chmod 400 "$tempdir/keytab"
mv "$tempdir/keytab" /run/secrets/keytabs/keycloak.keytab
