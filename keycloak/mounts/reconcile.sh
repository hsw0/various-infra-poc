#!/bin/bash
set -eu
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
realms=/run/configmaps/keycloak/realms
world=$realms/world
catalog=/run/configmaps/catalog/applications.yaml

# The directory and realm setup finished before Grouper approved the catalog.
if [[ ${1:-} == --catalog-only ]]; then
  exec java "${java_options[@]}" -jar "$cli" "--import.files.locations=$catalog"
fi

# AD 공급자를 처음 만들면 Keycloak이 krbPrincipalAttribute에 userPrincipalName을 넣는다. federation.yaml을 다시 적용해 이 값을 지운다.
java "${java_options[@]}" -jar "$cli" "--import.files.locations=$realms/master/realm.yaml,$world/federation.yaml"

# 첫 동기화 전에 Kerberos 기본값을 지워야 사용자의 이메일 주소가 principal로 남지 않는다.
# LDAP 동기화가 끝나 그룹 ID가 GUID로 정해지면 config-cli가 각 그룹에 클라이언트 역할을 연결한다.
world_files=(
  "$world/realm.yaml"
  "$world/authentication.yaml"
  "$world/profile.yaml"
  "$world/federation.yaml"
  "/run/configmaps/clients/*.yaml"
  "$world/groups.yaml"
  "$catalog"
  "$world/api-scopes.yaml"
  "$world/identity-providers.yaml"
  "$world/workloads.yaml"
)
IFS=,
exec java "${java_options[@]}" -jar "$cli" --import.behaviors.sync-user-federation=true \
  "--import.files.locations=${world_files[*]}"
