#!/bin/bash
set -eu
export KEYCLOAK_URL=http://keycloak:8080
export KEYCLOAK_USER="$KC_BOOTSTRAP_ADMIN_USERNAME"
export KEYCLOAK_PASSWORD="$KC_BOOTSTRAP_ADMIN_PASSWORD"
export IMPORT_CACHE_ENABLED=false
export IMPORT_VARSUBSTITUTION_ENABLED=true

# 다음 단계에서 설정을 불러올 때도 여러 파일에 나눠 선언한 항목과 AD에서 동기화한 그룹을 보존한다.
export IMPORT_MANAGED_GROUP=no-delete IMPORT_MANAGED_SUBGROUP=no-delete
export IMPORT_MANAGED_COMPONENT=no-delete
export IMPORT_MANAGED_ROLE=no-delete
# 새 앱은 realm.yaml의 기본 범위를 상속한다.
export IMPORT_MANAGED_CLIENTSCOPE=no-delete
# Backstage의 역할 범위를 적용할 때 내장 account-console의 범위도 보존한다.
export IMPORT_MANAGED_CLIENTSCOPEMAPPING=no-delete
export IMPORT_MANAGED_CLIENT=no-delete IMPORT_MANAGED_AUTHENTICATIONFLOW=no-delete

cli=/opt/keycloak/bin/keycloak-config-cli.jar
realms=/run/configmaps/keycloak/realms
world=$realms/world

# AD 공급자를 만들 때 Keycloak이 krbPrincipalAttribute에 기본값을 넣는다. 같은 설정을 한 번 더 적용해 이 값을 지운다.
java -Xmx256m -jar "$cli" "--import.files.locations=$realms/master/realm.yaml,$world/federation.yaml"

# 첫 동기화 전에 Kerberos 기본값을 지워야 사용자의 이메일 주소가 principal로 남지 않는다.
# LDAP가 GUID로 그룹을 만든 뒤에만 config-cli가 해당 그룹에 클라이언트 역할을 연결한다.
world_files=(
  "$world/realm.yaml"
  "$world/authentication.yaml"
  "$world/profile.yaml"
  "$world/federation.yaml"
  "$world/clients/*.yaml"
  "$world/groups.yaml"
  "/run/secrets/vault/applications.yaml"
  "$world/api-scopes.yaml"
  "$world/idp-demo.yaml"
)
IFS=,
exec java -Xmx256m -jar "$cli" --import.behaviors.sync-user-federation=true \
  "--import.files.locations=${world_files[*]}"
