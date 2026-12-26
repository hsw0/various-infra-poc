#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."

fixture_engine() {
  [[ $1 == exec && $2 == -T ]] || return 1
  shift 2
  case "$*" in
    'toolbox sha256sum '*)
      [[ $* == *'/run/configmaps/portal/scim-connections.yaml'* ]] || return 1
      echo "fixture-file ${endpoint:-sample-url}"
      ;;
    'toolbox kubectl -n portal get '*)
      [[ $* == *scimconnections.portal.syscall.io* ]] || return 1
      if [[ ${empty:-} == yes ]]; then echo '{"items":[]}'; return; fi
      printf '{"items":[{"kind":"Component","metadata":{"name":"vpn","uid":"%s"},"spec":{}},
        {"kind":"AccessPolicy","metadata":{"name":"vpn"},"spec":{"approvers":["%s"]}},
        {"kind":"ScimConnection","metadata":{"name":"vpn"},"spec":{"baseUrl":"%s"}}]}' \
        "${uid:-first}" "${reviewer:-sample-reviewer}" "${endpoint:-sample-url}"
      ;;
    'ad ldbsearch '*)
      [[ $* == *" sAMAccountName objectSid objectGUID mS-DS-ConsistencyGuid" ]] || return 1
      if [[ $* == *"OU=Groups,"* ]]; then
        printf 'sAMAccountName: sample-group\nmS-DS-ConsistencyGuid:: %s\n' "${group:-sample-group-id}"
      else
        printf 'sAMAccountName: sample-user\nmS-DS-ConsistencyGuid:: %s\n' "${person:-sample-user-id}"
      fi
      ;;
    'toolbox poc-runtime psql '*)
      [[ ${failed:-} != yes ]] || return 1
      grep -q 'portal_seat_requests' && echo "${seat:-sample-seat}"
      return 0
      ;;
    *) return 1 ;;
  esac
}
export -f fixture_engine
export CONTAINER_ENGINE=fixture_engine
state() { bash scripts/portal-state.sh "$@"; }

baseline=$(state cluster)
[[ $baseline != *sample-* && $(wc -l <<<"$baseline") == 5 ]]
[[ $(uid=second state cluster) == "$baseline" ]]
changed=$(reviewer=other state cluster)
[[ $changed != "$baseline" ]]
changed=$(seat=changed state cluster)
[[ $changed != "$baseline" ]]
[[ $(person=other state cluster) != "$baseline" ]]
[[ $(group=other state cluster) != "$baseline" ]]
[[ $(endpoint=other state cluster) != "$baseline" ]]
files=$(state file)
[[ $files == file* && $files != *sample-* && $(endpoint=other state file) != "$files" ]]
if empty=yes state cluster >/dev/null; then exit 1; fi
if failed=yes state file >/dev/null; then exit 1; fi
if state missing >/dev/null 2>&1; then exit 1; fi
