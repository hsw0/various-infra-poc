#!/bin/bash
set -euo pipefail
export KEYCLOAK_URL=http://keycloak
export KEYCLOAK_USER="$KC_BOOTSTRAP_ADMIN_USERNAME"
export KEYCLOAK_PASSWORD="$KC_BOOTSTRAP_ADMIN_PASSWORD"
export IMPORT_CACHE_ENABLED=false
export IMPORT_VARSUBSTITUTION_ENABLED=true

# 여러 파일을 차례로 적용해도 앞선 파일의 설정과 AD에서 동기화한 그룹은 유지한다.
export IMPORT_MANAGED_GROUP=no-delete IMPORT_MANAGED_SUBGROUP=no-delete
export IMPORT_MANAGED_COMPONENT=no-delete
export IMPORT_MANAGED_ROLE=no-delete
# 새 앱은 realm.yaml의 기본 범위를 상속한다.
export IMPORT_MANAGED_CLIENTSCOPE=no-delete
# Backstage의 역할 범위를 적용할 때 내장 account-console의 범위도 보존한다.
export IMPORT_MANAGED_CLIENTSCOPEMAPPING=no-delete
export IMPORT_MANAGED_CLIENT=no-delete IMPORT_MANAGED_AUTHENTICATIONFLOW=no-delete

cli=/opt/keycloak/bin/keycloak-config-cli.jar
java_options=(-Xms64m -Xmx128m -XX:+UseZGC -XX:ZUncommitDelay=60 -XX:+AlwaysPreTouch -XX:ActiveProcessorCount=2)
world=/run/configmaps/keycloak
scim=/run/configmaps/clients/scim-ui.yaml
catalog=/run/configmaps/catalog/applications.yaml

# The directory and realm setup finished before Grouper approved the catalog.
if [[ ${1:-} == --catalog-only ]]; then
  exec java "${java_options[@]}" -jar "$cli" "--import.files.locations=$catalog"
fi

# Spring Security discovers the issuer at startup. No directory sync is needed for discovery.
if [[ ${1:-} != --integrations-only ]]; then
  java "${java_options[@]}" -jar "$cli" \
    "--import.files.locations=$world/master.yaml,$world/realm.yaml,$world/authentication.yaml,$world/profile.yaml,$scim"
  if [[ ${1:-} == --realm-only ]]; then
    # curl treats .localhost as loopback. Check the same TLS endpoint and issuer as the UI.
    curl -fsS --noproxy '*' --connect-to "::$GATEWAY_PODS:" --cacert /run/configmaps/trust/gateway.pem \
      --retry 8 --retry-all-errors --retry-delay 3 --connect-timeout 3 --max-time 8 \
      "$OIDC_ISSUER/.well-known/openid-configuration" | grep -F "\"issuer\":\"$OIDC_ISSUER\"" >/dev/null
    exit 0
  fi
fi

# AD 공급자를 처음 만들면 Keycloak이 krbPrincipalAttribute에 userPrincipalName을 넣는다.
# 첫 동기화 전에 federation.yaml을 다시 적용해 이 값을 지운다.
java "${java_options[@]}" -jar "$cli" "--import.files.locations=$world/federation.yaml"

# LDAP 동기화로 그룹 ID가 GUID로 정해진 뒤 각 그룹에 클라이언트 역할을 연결한다.
world_files=("$world/federation.yaml")
for client in /run/configmaps/clients/*.yaml; do
  if [[ $client != "$scim" ]]; then world_files+=("$client"); fi
done
world_files+=(
  "$world/groups.yaml"
  "$catalog"
  "$world/api-scopes.yaml"
  "$world/identity-providers.yaml"
  "$world/workloads.yaml"
)
IFS=,
exec java "${java_options[@]}" -jar "$cli" --import.behaviors.sync-user-federation=true \
  "--import.files.locations=${world_files[*]}"
