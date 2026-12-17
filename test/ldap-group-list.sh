#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
engine=${CONTAINER_ENGINE:-docker}
team=team-Test-$(openssl rand -hex 6)
ad() { "$engine" compose exec -T ad samba-tool group "$@"; }
wait_and_check() {
  local log present attempt
  # The independent GUID initializer runs every minute. The import then has a 30s cycle.
  for ((attempt = 0; attempt < 75; attempt++)); do
    present=$(
      "$engine" compose exec -T postgres psql -XAt -U postgres -d grouper -v team="$team" <<'SQL'
select exists (select 1 from grouper.grouper_memberships_lw_v
               where group_name = 'access:org:' || :'team' and list_name = 'members' and subject_source = 'ad'),
       exists (select 1 from grouper.grouper_memberships_lw_v
               where group_name = 'access:org:Grouper-Admin' and list_name = 'members' and subject_source = 'ad');
SQL
    )
    if [[ "$1:$present" == 'revoked:t|f' || "$1:$present" == 'restored:t|t' ]]; then break; fi
    sleep 2
  done
  if [ "$attempt" = 75 ]; then
    echo "Timed out waiting for the directory loader ($1)." >&2
    return 1
  fi
  log=$(mktemp)
  if ! "$engine" compose exec -T -e TEST_TEAM="$team" -e TEST_PHASE="$1" \
    -e "VERIFY_ORGANIZATION=$(<test/ldap-group-list.gsh)" grouper-web \
    /opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh -lightWeightProfile -runarg \
    'evaluate(System.getenv("VERIFY_ORGANIZATION"))' >"$log" 2>&1 ||
    ! grep -oE "Verified directory loader phase $1$" "$log"; then
    tail -35 "$log" >&2
    rm "$log"
    return 1
  fi
  rm "$log"
}
if [ "$(ad listmembers 'Grouper Admin')" != admin ]; then
  echo 'This test requires the demo Grouper Admin group to contain only admin.' >&2
  exit 1
fi
ad add "$team" --groupou=OU=Groups,OU=World
cleanup() {
  ad addmembers 'Grouper Admin' admin
  ad delete "$team"
  wait_and_check restored
}
trap cleanup EXIT
ad addmembers "$team" alice
ad removemembers 'Grouper Admin' admin
wait_and_check revoked
