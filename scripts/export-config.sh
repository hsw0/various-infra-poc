#!/usr/bin/env bash
set -euo pipefail

# Allow only the source files consumed by the runtime and the test container.
# Do not archive directories or expand globs that could include local secrets.
tests=(tests/{__init__,base_routes,verify,verify_kcp_oidc,verify_login,verify_metrics,verify_reload}.py)
if [[ ${1:-} == --tests ]]; then
  files=("${tests[@]}")
  shift
else
  files=(
    ad/mounts/{ad.sh,contractors.psv,dc-policy.conf,idmap_init.ldif,service-access.sh,staff.psv}
    backstage/mounts/{app-config.backend.yaml,app-config.integrations.yaml,examples/catalog.yaml}
    bootstrap/{__main__.py,certs.sh,directory.py,kcp.sh,metrics.sh,permissions.py,roster.py,sync_access.py,tool_clients.py,tool_routes.py}
    config/kcp/{access,metrics-endpoint-crd,metrics-export,metrics,workspace}.yaml
    config/kcp/crds/{network,watch}.yaml
    gateway/config/crds/gatewayerrorpolicy.yml
    portal/config/crds/{accesspolicies,components}.yaml
    portal/config/{components,permissions,tool-routes}.yaml
    config/resource/{aspire,headlamp,rls}.yaml
    config/resource/{example-httpbun,system}.yml
    gateway/config/routes/{app,example-gateway,example-naver,grouper}.yml
    gateway/config/identity/{keycloak,oidc-local}.yml
    gateway/config/limits/{kubernetes-fixed-quota,orca,rls-patch,routes,shared-ip}.yml
    gateway/config/errors/gateway-errors.yml
    gateway/mounts/errors.lua
    gateway/config.yaml
    grouper/mounts/connections/{ad,directory-loader,grouper,grouper-loader,grouper-ui,subject}.properties
    grouper/mounts/scripts/{ad-consistency-guid,bootstrap,directory-groups,employment,organization,portal-licenses,portal-workflow,scim-accounts,seed}.gsh
    grouper/templates/scim-{generic,jobs,provisioner,targets}.properties
    grouper/mounts/scripts/forms/licenseDesk.gsh
    keycloak/mounts/{krb5.conf,reconcile.sh,realms/master/realm.yaml}
    keycloak/mounts/realms/world/{api-scopes,application,authentication,federation,groups,idp-demo,profile,realm}.yaml
    keycloak/mounts/realms/world/clients/{aspire,backstage,gateway,grouper,kubernetes,scim-ui}.yaml
    mailpit/mounts/smtp-cert.cnf
    mock-idp/mounts/{accounts.html,config.json}
    postgres/mounts/{backstage,employment,init-db,licenses,seat-requests,workflow-notifications}.sql
    postgres/mounts/scim/{check.sql,init.sql,schema/LICENSE}
    postgres/mounts/scim/schema/sql/{V1__init_common_schema,V2__alter_request_path_to_text,V3__add_case_insensitive_user_name_unique_index}.sql
    postgres/mounts/scim/schema/sql/{V4__create_scim_async_events,V5__security_integrity_constraints}.sql
    bootstrap/bin/{poc-init,poc-runtime}
    valkey/valkey.conf
    "${tests[@]}"
  )
fi

if (($# > 1)); then
  printf 'Usage: %s [--tests] [empty destination directory]\n' "$0" >&2
  exit 2
fi
case ${1:-} in
  /* | '') destination=${1:-} ;;
  *) destination=$PWD/$1 ;;
esac
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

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

archive() { tar -cf - -- "${files[@]}"; }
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
