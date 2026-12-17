#!/bin/sh
set -eu
base=DC=directory,DC=poc,DC=test
people=OU=Users,OU=World,$base
groups=OU=Groups,OU=World,$base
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
groups_acl=$(samba-tool dsacl get --objectdn="$groups")
user_class=bf967aba-0de6-11d0-a285-00aa003049e2
group_class=bf967a9c-0de6-11d0-a285-00aa003049e2
object_guid=bf9679e7-0de6-11d0-a285-00aa003049e2
consistency_guid=23773dc2-b63a-11d2-90e1-00c04fd91ab1

# Match the initializer's one-level search. Only direct children inherit (CI, NP, IO).
grant_identifiers() {
  for sid in "$grouper_sid" "$keycloak_sid"; do
    grant "$1" "$2" "(OA;CINPIO;RP;$object_guid;$3;$sid)"
  done
  grant "$1" "$2" "(OA;CINPIO;RP;$consistency_guid;$3;$keycloak_sid)"
  grant "$1" "$2" "(OA;CINPIO;RPWP;$consistency_guid;$3;$grouper_sid)"
}
grant_identifiers "$people" "$people_acl" "$user_class"
grant_identifiers "$groups" "$groups_acl" "$group_class"

# ad.sh removes Authenticated Users from Pre-Windows 2000 Compatible Access.
# Keycloak's AD mapper treats a missing userAccountControl as an enabled account.
account_control=bf967a68-0de6-11d0-a285-00aa003049e2
grant "$people" "$people_acl" "(OA;CINPIO;RP;$account_control;$user_class;$keycloak_sid)"
job_family=bf967931-0de6-11d0-a285-00aa003049e2
member_of=bf967991-0de6-11d0-a285-00aa003049e2
for attribute in "$job_family" "$member_of"; do
  grant "$people" "$people_acl" "(OA;CIIO;RP;$attribute;$user_class;$grouper_sid)"
done

# Delegate only the member attribute of the catalog's Portal-* groups to Grouper.
member_ace="(OA;;WP;bf9679c0-0de6-11d0-a285-00aa003049e2;;$grouper_sid)"
set -f
for group in $PORTAL_GROUPS; do
  case "$group" in
    *[!A-Za-z0-9-]*|Portal-) exit 1 ;;
    Portal-*) ;;
    *) exit 1 ;;
  esac
  dn="CN=$group,$groups"
  acl=$(samba-tool dsacl get --objectdn="$dn")
  grant "$dn" "$acl" "$member_ace"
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
