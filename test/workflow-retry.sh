#!/bin/bash
# Run with bash on an idle demo stack. Only this test's GSH process changes SMTP.
set -euo pipefail
cd "$(dirname "$0")/.."
engine=${CONTAINER_ENGINE:-docker}
compose() { "$engine" compose "$@"; }
running_worker() { compose ps -q --status running grouper-worker; }

# Own the workflow ticks while the membership and its completion log disagree.
# Preserve an already stopped worker and restore a running one even on failure.
worker=$(running_worker)
if [[ -n $worker ]]; then
  trap 'compose start grouper-worker || exit 1' EXIT
  trap 'exit 129' HUP
  trap 'exit 130' INT
  trap 'exit 143' TERM
  compose stop grouper-worker
fi
worker=$(running_worker)
[[ -z $worker ]] || { echo 'The Grouper worker is still running.' >&2; exit 1; }

gsh=/opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh
if ! output=$(compose exec -T -e "WORKFLOW_RETRY_SOURCE=$(<test/workflow-retry.gsh)" grouper-web \
    "$gsh" -lightWeightProfile -runarg 'evaluate(System.getenv("WORKFLOW_RETRY_SOURCE"))' 2>&1) ||
    ! grep -oE 'Verified SMTP failure, blocked return, retry and no re-grant$' <<<"$output"; then
  tail -40 <<<"$output" >&2
  exit 1
fi
