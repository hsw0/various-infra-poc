#!/bin/bash
set -eu
export KEYCLOAK_URL=http://keycloak:8080
export KEYCLOAK_USER="$KC_BOOTSTRAP_ADMIN_USERNAME"
export KEYCLOAK_PASSWORD="$KC_BOOTSTRAP_ADMIN_PASSWORD"
export IMPORT_CACHE_ENABLED=false
export IMPORT_VARSUBSTITUTION_ENABLED=true
export IMPORT_MANAGED_GROUP=no-delete IMPORT_MANAGED_SUBGROUP=no-delete
export IMPORT_MANAGED_COMPONENT=no-delete
export IMPORT_MANAGED_ROLE=no-delete
export IMPORT_MANAGED_CLIENT=no-delete IMPORT_MANAGED_AUTHENTICATIONFLOW=no-delete
cli=/opt/keycloak/bin/keycloak-config-cli.jar
realms=/run/configmaps/keycloak/realms
world=$realms/world
# Keycloak sets krbPrincipalAttribute when it creates an AD provider.
# Apply the same federation definition again after creation to clear that default.
java -Xmx256m -jar "$cli" "--import.files.locations=$realms/master/realm.yaml,$world/federation.yaml"
exec java -Xmx256m -jar "$cli" \
  "--import.files.locations=$world/realm.yaml,$world/clients/*.yaml,$world/groups.yaml,$world/federation.yaml,$world/idp-demo.yaml"
