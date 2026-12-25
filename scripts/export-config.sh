#!/usr/bin/env bash
set -euo pipefail

# Allow only public source files consumed by the runtime and test container.
files=(
  ad/mounts/{ad.sh,contractors.psv,dc-policy.conf,idmap_init.ldif,service-access.sh,staff.psv}
  backstage/mounts/{app-config.backend.yaml,app-config.integrations.yaml,examples/catalog.yaml}
  backstage/mounts/postgres/init.sql
  bootstrap/{__main__.py,directory.py,kube.py,policies.sh,permissions.py,roster.py,scim.py,sync_access.py,tool_clients.py,tool_routes.py}
  toolbox/config/kubeconfig.yaml
  portal/config/{components,permissions,scim-connections,tool-routes}.yaml
  gateway/config/routes/{app,example-gateway,example-httpbun,example-naver,grouper}.yml
  gateway/config/identity/{keycloak,oidc-local,workload}.yml
  gateway/config/limits/{kubernetes-fixed-quota,orca,rls-patch,routes,shared-ip}.yml
  gateway/config/observability/aspire.yml
  gateway/config/errors/gateway-errors.yml
  gateway/mounts/errors.lua
  grouper/mounts/connections/{ad,directory-loader,grouper,grouper-loader,grouper-ui,subject}.properties
  grouper/mounts/events/{grouper-loader,grouper.client}.properties
  grouper/mounts/postgres/{employment,init,licenses,relay,seat-requests,workflow-notifications}.sql
  grouper/mounts/scripts/{ad-consistency-guid,bootstrap,directory-groups,employment,notifications,organization,portal-licenses,portal-workflow,scim-accounts,seed}.gsh
  grouper/templates/scim-{generic,jobs,provisioner,targets}.properties
  grouper/mounts/scripts/forms/licenseDesk.gsh
  keycloak/mounts/{krb5.conf,reconcile.sh,realms/master/realm.yaml}
  keycloak/mounts/postgres/init.sql
  keycloak/mounts/realms/world/{api-scopes,application,application-openbao,application-rabbitmq,application-vaultwarden,authentication,federation,groups,identity-providers,profile,realm,workloads}.yaml
  mock-idp/mounts/{accounts.html,config.json}
  otel-collector/mounts/collector.yaml
  postgres/mounts/init-toolbox.sql
  scimsandbox/mounts/postgres/{check,init}.sql
  scimsandbox/mounts/postgres/schema/sql/{V1__init_common_schema,V2__alter_request_path_to_text,V3__add_case_insensitive_user_name_unique_index}.sql
  scimsandbox/mounts/postgres/schema/sql/{V4__create_scim_async_events,V5__security_integrity_constraints}.sql
  bootstrap/bin/{poc-init,poc-runtime}
  vaultwarden/mounts/{vaultwarden.env,postgres/init.sql}
  tests/{__init__,base_routes,verify,verify_oidc,verify_workload,verify_login,verify_metrics,verify_reload}.py
)

if (($# > 1)); then
  printf 'Usage: %s [empty destination directory]\n' "$0" >&2
  exit 2
fi
case ${1:-} in
  /* | '') destination=${1:-} ;;
  *) destination=$PWD/$1 ;;
esac
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

clients=keycloak/mounts/realms/world/clients
if [[ $(git rev-parse --show-toplevel 2>/dev/null || :) == "$(pwd -P)" ]]; then
  while IFS= read -r -d '' file; do
    files+=("$file")
  done < <(git ls-files -z -- ":(glob)$clients/*.yaml")
else
  # An exported snapshot only contains client files selected at the source.
  shopt -s nullglob
  files+=("$clients/"*.yaml)
  shopt -u nullglob
fi

for file in "${files[@]}"; do
  if [[ ! -f $file || -L $file ]]; then
    printf 'Expected a regular file: %s\n' "$file" >&2
    exit 1
  fi
  dir=${file%/*}
  while [[ $dir != "$file" ]]; do
    if [[ -L $dir ]]; then
      printf 'Refusing a symlink in the export path: %s\n' "$dir" >&2
      exit 1
    fi
    file=$dir
    dir=${file%/*}
  done
done

archive() { COPYFILE_DISABLE=1 tar -cf - -- "${files[@]}"; }
if [[ -z $destination ]]; then
  archive
else
  if [[ ! -d $destination || -L $destination || -n $(ls -A -- "$destination") ]]; then
    printf 'Expected an empty destination directory: %s\n' "$destination" >&2
    exit 1
  fi
  archive | tar -xf - -C "$destination"
  chmod -R a+rX "$destination"
fi
