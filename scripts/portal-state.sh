#!/bin/bash
# Compare logical identities and grants before and after an offline restore.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/host.sh
if [[ $# != 1 || ($1 != file && $1 != cluster) ]]; then
  echo "Usage: bash scripts/portal-state.sh file|cluster" >&2
  exit 2
fi
read_service() { "${CONTAINER_ENGINE:-./scripts/k8s/engine.py}" exec -T "$@"; }
query() { read_service toolbox poc-runtime psql -qAt -d "$1"; }
digest() {
  local hash
  hash=$(sha256sum -)
  printf '%s  %s\n' "$1" "${hash%% *}"
}

if [[ $1 == file ]]; then
  read_service toolbox sha256sum /run/configmaps/portal/{components,permissions,scim-connections}.yaml | digest file
else
  read_service toolbox kubectl -n portal get \
    components.portal.syscall.io,accesspolicies.portal.syscall.io,scimconnections.portal.syscall.io -o json |
    jq -ceS '.items | select(any(.kind == "Component") and any(.kind == "AccessPolicy"))
      | map({kind, name: .metadata.name, spec}) | sort_by(.kind, .name)' |
    digest cluster
fi
# Keep each identity associated with its login. Sorting individual attribute
# lines would miss a swap of two employees' consistency GUIDs.
for ou in Users Groups; do
  read_service ad ldbsearch --sorted -H /var/lib/samba/private/sam.ldb -s one \
    -b "OU=$ou,OU=World,DC=directory,DC=poc,DC=test" '(|(objectClass=user)(objectClass=group))' \
    sAMAccountName objectSid objectGUID mS-DS-ConsistencyGuid |
    grep -Ei '^(sAMAccountName|objectSid|objectGUID|mS-DS-ConsistencyGuid):' || exit 1
done | digest directory
query grouper <<'SQL' | digest requests
SELECT id, service, applicant, seat, cents, state, reviewer FROM ext.portal_seat_requests ORDER BY id;
SELECT id, group_name, applicant, state, applying FROM ext.portal_workflow_applications ORDER BY id;
SELECT id, group_name, recipient FROM relay.portal_workflow_notifications WHERE action = 'request' ORDER BY 1,2,3;
SQL
query grouper <<'SQL' | digest grants
SELECT group_name, subject_id FROM grouper.grouper_memberships_lw_v
WHERE subject_source = 'ad' AND list_name = 'members' AND (group_name LIKE 'access:%' OR group_name LIKE 'app:%')
ORDER BY 1,2;
SELECT target_id, group_id FROM license.target ORDER BY 1;
SELECT target_id, group_id, subject_id, seat, cents FROM license.desired_seats ORDER BY 1,2,3;
SELECT target_id, group_id, subject_id, seat, cents, managed FROM license.observed_seats ORDER BY 1,2,3;
SELECT subject_id, login, service, member_id, user_id FROM ext.portal_paused_accounts ORDER BY 1,3;
SQL
query scim <<'SQL' | digest scim
-- Offline recovery comparison of the simulator's own storage, including inactive accounts.
SELECT u.workspace_id, u.id, u.external_id, u.user_name, u.active,
       array_agg(g.display_name ORDER BY g.display_name) FILTER (WHERE g.id IS NOT NULL)
FROM scim.scim_users u
LEFT JOIN scim.scim_group_memberships m ON (m.workspace_id, m.member_value) = (u.workspace_id, u.id)
LEFT JOIN scim.scim_groups g ON (g.workspace_id, g.id) = (m.workspace_id, m.group_id)
GROUP BY u.id ORDER BY 1,2;
SQL
