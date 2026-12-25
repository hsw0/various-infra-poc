#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ -z ${CONTAINER_ENGINE:-} ]]; then
  exec ./poc up "$@"
fi
lab() { "$CONTAINER_ENGINE" "$@"; }
toolbox() { lab exec -T toolbox poc-runtime "$@"; }
wait_for_directory() {
  # A successful run from a previous startup does not cover the current changes.
  local job=$1 since=$2 status deadline
  deadline=$((SECONDS + 180))
  while ((SECONDS < deadline)); do
    status=$(toolbox psql -qAt -d grouper -v since="$since" -v job="OTHER_JOB_$job" <<'SQL'
SELECT to_regclass('grouper.grouper_loader_log') IS NOT NULL AS ready \gset
\if :ready
SELECT status FROM grouper.grouper_loader_log
 WHERE job_name = :'job'
   AND started_time >= (:'since'::timestamptz AT TIME ZONE 'UTC') AND ended_time IS NOT NULL
 ORDER BY started_time DESC LIMIT 1;
\endif
SQL
)
    case "$status" in
      SUCCESS) return ;;
      ''|WARNING|STARTED) sleep 3 ;;
      *) echo "Grouper $job ended with $status. Check the daemon log." >&2; return 1 ;;
    esac
  done
  echo "Timed out waiting for Grouper $job. Check the daemon schedule and log." >&2
  return 1
}
wait_for_grouper() {
  progress grouper 'Check Grouper and SCIM'
  lab wait scim grouper-web scim-ui
  toolbox wait-grouper
}
seed_grouper() {
  local seed_exit=0 installed
  progress seed 'Load directory groups, permissions and approval workflows'
  toolbox psql -f scim/check.sql || seed_exit=$?
  if ((seed_exit == 0)); then
    # Compile the scripts together in one Grouper session.
    lab exec -T grouper-web "$gsh" -lightWeightProfile -runarg \
      'evaluate(new File("/run/grouper/scripts/bootstrap.gsh")); evaluate(new File("/run/grouper/scripts/seed.gsh"))' || seed_exit=$?
  fi
  if ((seed_exit)); then
    # AD may already have suspended staff. A rejected policy must not prevent
    # revocation against the last published catalog of an existing installation.
    if [[ $catalog_pending == true && $inactive == true ]]; then
      installed=$(toolbox psql -qAt -d grouper -c \
        "select to_regclass('ext.portal_workflow_applications') is not null
          and to_regclass('ext.portal_seat_requests') is not null
          and to_regclass('license.comparison') is not null")
      if [[ $installed == t ]]; then
        echo 'Keeping the deployed catalog for employment changes. Check reviewer handover before retrying.' >&2
        reconcile_employment
      fi
    fi
    task=seed
    exit "$seed_exit"
  fi
}
reconcile_employment() {
  local paused
  progress worker 'Start Grouper provisioning and check the SCIM UI'
  paused=$(toolbox psql -f grouper/employment.sql -qAt)
  if [[ $inactive == true ]]; then
    progress employment 'Close pending requests and return employee access'
    # A worker may already hold a completed approval in memory. Do not let
    # it reapply that membership after the employee has left.
    lab stop grouper-worker
    lab exec -T grouper-web "$gsh" -lightWeightProfile -runarg \
      'evaluate(new File("/run/grouper/scripts/employment.gsh"))'
  fi
  access_since=$(toolbox psql -qAt -c 'select now()')
  lab enable-provisioning
  if [[ $seed_job == true ]]; then wait_for_grouper; fi
  toolbox wait-scim-ui
  if [[ $inactive == true || $paused == t ]]; then
    # Keep provisioning running so a delayed group removal can finish even
    # if the account cannot yet be reactivated.
    progress accounts 'Reconcile service accounts for leave, departure and return'
    lab exec -T grouper-web "$gsh" -lightWeightProfile -runarg \
      'evaluate(new File("/run/grouper/scripts/scim-accounts.gsh"))'
  fi
}
progress() {
  task=$1
  printf '\n[%s] %s\n' "$1" "$2" >&2
}
report_exit() {
  local status=$1
  if ((status)) && [[ -n $task ]]; then
    printf 'Startup stopped at [%s] (exit %s)\n' "$task" "$status" >&2
  fi
}
prepare_directory() {
  local portal_groups
  portal_groups=$(toolbox application-groups)
  lab exec -T -e "PORTAL_GROUPS=$portal_groups" ad sh -eu < "${POC_CONFIG_ROOT:-.}/ad/mounts/service-access.sh"
  if ! selected keycloak; then return; fi

  # No keytab is written to the node filesystem or passed on a command line.
  lab exec -T ad cat /run/secrets/keytabs/keycloak.keytab |
    lab exec -T toolbox kubectl -n keycloak create secret generic keycloak-keytab \
      --from-file=keycloak.keytab=/dev/stdin --dry-run=client -o json |
    lab exec -T toolbox kubectl apply --server-side -f -
}

# The launcher passes the selected workload names after submitting them to Flux.
workloads=${1:-}
if [[ $workloads == toolbox ]]; then exit 0; fi
selected() { [[ " $workloads " == *" $1 "* ]]; }

trap 'report_exit "$?"' EXIT
progress init 'Prepare credentials, approved routes and the Kubernetes API'
POC_GROUPER=false
if selected grouper-web; then POC_GROUPER=true; fi
source ./init-local.sh
# The catalog Job has written this run's roster and SCIM credentials to the shared volume.
jobs=()
selected postgres && jobs+=(database)
selected ad && jobs+=(directory)
if ((${#jobs[@]})); then
  progress data "Start initialization jobs for ${jobs[*]}"
  lab provision "${jobs[@]}"
fi
if selected ad; then
  progress ad 'Delegate directory access and export the Keycloak keytab'
  prepare_directory
fi
progress runtime 'Publish the catalog and start services with their credentials'
seed_job=false
if selected grouper-web; then
  gsh=/opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh
  catalog_pending=$(toolbox catalog-pending)
  inactive=$(toolbox inactive)
  # Rejections and employment changes must still reconcile against the deployed catalog.
  if [[ $catalog_pending == false && $inactive == false ]]; then
    # A clean node restart also has no scheduler. Never run its AD job concurrently.
    worker=$(lab kubectl -n grouper get deployment/grouper-worker --ignore-not-found -o name)
    if [[ -z $worker ]]; then seed_job=true; fi
  fi
fi
if [[ $seed_job == true ]]; then
  progress seed 'Initialize the registry, AD identities and approval workflows'
  toolbox psql -f scim/check.sql
  lab wire-runtime --init-grouper
else
  if selected keycloak; then identity_since=$(toolbox psql -qAt -c 'select now()'); fi
  lab wire-runtime
  if selected keycloak; then
    progress identity 'Wait for the scheduled AD identity check'
    lab wait grouper-worker
    wait_for_directory adConsistencyGuidInitializer "$identity_since"
  fi
fi
if selected keycloak; then
  progress sso 'Wait for the world realm and configure directory federation and clients'
  lab wait keycloak
  lab exec -T keycloak bash /run/configmaps/keycloak/reconcile.sh --integrations-only
fi
if selected grouper-web; then
  if [[ $seed_job == false ]]; then
    wait_for_grouper
    seed_grouper
  fi
  lab provision workflows
  if [[ $catalog_pending == true ]]; then
    progress publish 'Publish the approved application routes, clients and catalog'
    scim_revision=$(toolbox scim-directory-revision)
    lab exec -T --user 10001:10001 toolbox /poc/.venv/bin/python -m bootstrap.sync_access --promote
    lab provision promote
    promoted_scim_revision=$(toolbox scim-directory-revision)
    if [[ $scim_revision != "$promoted_scim_revision" ]]; then
      lab provision scim
    fi
    lab wire-runtime --catalog-only
    lab wait keycloak grouper-web
    lab exec -T keycloak bash /run/configmaps/keycloak/reconcile.sh --catalog-only
  fi
  reconcile_employment
  # Keycloak checks AD group membership on the very first application login.
  progress access 'Wait for Grouper to publish application memberships to AD'
  wait_for_directory directoryGroups "$access_since"
fi
if selected keycloak; then toolbox verify-issuers; fi
if selected backstage; then
  progress backstage 'Check the portal and its groups API'
  lab wait backstage
  toolbox wait-backstage
fi
