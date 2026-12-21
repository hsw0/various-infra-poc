#!/bin/bash
# Run against a joined toolbox with the demo password on stdin.
set -eu -o pipefail
engine=${CONTAINER_ENGINE:-./scripts/k8s/engine.py}
if result=$("$engine" exec -T --user nobody toolbox env KRB5CCNAME=FILE:/dev/null ssh \
  -o BatchMode=yes -o GSSAPIAuthentication=yes -o StrictHostKeyChecking=yes \
  -o UserKnownHostsFile=/var/lib/poc/toolbox/known_hosts alice@toolbox.directory.poc.test true </dev/null 2>&1); then
  echo 'SSH accepted a session without a ticket' >&2
  exit 1
fi
[[ $result == *'Permission denied (gssapi-with-mic)'* ]] || {
  echo "$result" >&2
  exit 1
}
# shellcheck disable=SC2016 # The remote login shell expands these values.
"$engine" exec -T --user nobody toolbox toolbox-ssh alice \
  'test "$(id -un)" = alice && test "$PWD" = /home/alice && id'
