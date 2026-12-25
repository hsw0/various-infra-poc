#!/bin/sh
set -eu
chmod go-w /etc/samba /var/lib/samba
include='include = /opt/poc/dc-policy.conf'
if ! grep -Fxq "$include" /etc/samba/smb.conf; then
  printf '\n[global]\n%s\n' "$include" >>/etc/samba/smb.conf
fi
base=DC=directory,DC=poc,DC=test
partitions="CN=Partitions,CN=Configuration,$base"
db=/var/lib/samba/private/sam.ldb
samba-tool domain passwordsettings set --complexity=off --min-pwd-length=8 --quiet
quota=$(/usr/bin/ldbsearch -H "$db" -b "$base" -s base ms-DS-MachineAccountQuota)
if ! printf '%s\n' "$quota" | grep -Fxq 'ms-DS-MachineAccountQuota: 0'; then
  printf '%s\n' "dn: $base" 'changetype: modify' \
    'replace: ms-DS-MachineAccountQuota' 'ms-DS-MachineAccountQuota: 0' | /usr/bin/ldbmodify -H "$db"
fi
for suffix in example.org xwf.example.org; do
  registered=$(/usr/bin/ldbsearch -H "$db" -b "$partitions" -s base "(uPNSuffixes=$suffix)" dn)
  if ! printf '%s\n' "$registered" | grep -q '^dn: '; then
    printf '%s\n' "dn: $partitions" 'changetype: modify' 'add: uPNSuffixes' "uPNSuffixes: $suffix" |
      /usr/bin/ldbmodify -H "$db"
  fi
done
compat_group='Pre-Windows 2000 Compatible Access'
# S-1-5-11 is Authenticated Users.
members=$(samba-tool group listmembers "$compat_group")
if printf '%s\n' "$members" | grep -Fxq 'S-1-5-11'; then
  samba-tool group removemembers "$compat_group" --member-dn="CN=S-1-5-11,CN=ForeignSecurityPrincipals,$base"
fi
people=OU=Users,OU=World
services=OU=Services,OU=World
for ou in OU=World "$people" "$services" OU=Groups,OU=World; do
  if ! samba-tool ou listobjects "$ou,$base" >/dev/null 2>&1; then
    samba-tool ou create "$ou,$base"
  fi
done
settings=$(samba-tool forest directory_service show)
current=$(printf '%s\n' "$settings" | awk 'sub(/^dsheuristics: /, "") { print; found=1 } END { exit !found }')
if [ "$current" = '<NO VALUE>' ]; then current=''; fi
# Enable List Object and computer ACL enforcement, preserving unrelated positions.
flags=$(printf '%s\n' "$current" | awk '{
  s=$0
  while (length(s) < 29) s=s "0"
  for (i=1; i<=length(s); i++) {
    if (i==3 || i==10 || i==28 || i==29) printf "1"
    else if (i==20) printf "2"
    else printf "%s", substr(s,i,1)
  }
}')
if [ "$current" != "$flags" ]; then
  samba-tool forest directory_service dsheuristics "$flags"
fi
acl=$(samba-tool dsacl get --objectdn="$services,$base")
if printf '%s\n' "$acl" | grep -Fq '(A;;LCRPLORC;;;AU)'; then
  samba-tool dsacl set --objectdn="$services,$base" --sddl='(A;;RPRC;;;AU)' >/dev/null
  samba-tool dsacl delete --objectdn="$services,$base" --sddl='(A;;LCRPLORC;;;AU)' >/dev/null
fi
