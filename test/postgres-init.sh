#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
engine=${CONTAINER_ENGINE:-docker}
# Reverse the target locale settings to catch reliance on cluster defaults.
# Expand the script's variables inside the PostgreSQL container.
# shellcheck disable=SC2016
"$engine" compose exec -T --user postgres postgres sh -eu -c '
  cluster=$(mktemp -d)
  export PGHOST="$cluster" PGDATABASE=postgres
  trap '\''pg_ctl -D "$cluster/data" -m fast stop >/dev/null 2>&1 || true; rm -rf "$cluster"'\'' EXIT
  initdb -D "$cluster/data" --locale=C --lc-collate=C.UTF-8 --encoding=UTF8 \
    --auth-local=peer --auth-host=scram-sha-256 >/dev/null
  pg_ctl -D "$cluster/data" -l "$cluster/log" -o "-c listen_addresses= -k $cluster" -w start >/dev/null
  # A different template1 collation also catches a missing TEMPLATE template0.
  psql -X -v ON_ERROR_STOP=1 -f - >/dev/null
  psql -X -v ON_ERROR_STOP=1 -f /opt/poc/init-db.sql >/dev/null
  psql -X -v ON_ERROR_STOP=1 -f /opt/poc/scim/init.sql >/dev/null
  test "$(psql -XAt -d scim -c "SELECT name FROM scim.workspaces ORDER BY name")" = "IAM Identity Center
WorkOS"
  # A previous installation may have the old IAM label, plus local changes.
  psql -X -v ON_ERROR_STOP=1 -d scim -c "
    UPDATE scim.workspaces SET name = CASE name WHEN \$\$IAM Identity Center\$\$ THEN \$\$Grouper PoC\$\$ ELSE \$\$Custom WorkOS\$\$ END;
    UPDATE scim.workspace_tokens SET revoked = true, token_hash = repeat(md5(id::text), 2)" >/dev/null
  psql -X -v ON_ERROR_STOP=1 -f /opt/poc/scim/init.sql >/dev/null
  test "$(psql -XAt -d scim -c "SELECT count(*) FROM scim.workspaces")" = 2
  test "$(psql -XAt -d scim -c "SELECT name FROM scim.workspaces ORDER BY name")" = "Custom WorkOS
IAM Identity Center"
  test "$(psql -XAt -d scim -c "SELECT token_hash FROM scim.workspace_tokens WHERE revoked ORDER BY name")" = "$SCIM_TOKEN_HASH
$SCIM_WORKOS_TOKEN_HASH"
  # Grouper publishes the view before the Backstage login exists.
  psql -Xq -v ON_ERROR_STOP=1 -d grouper -c "
    SET ROLE svc_grouper; CREATE VIEW grouper.portal_workflow_notifications AS SELECT 1 AS id"
  for pass in 1 2; do
    psql -X -v ON_ERROR_STOP=1 -f /opt/poc/backstage.sql >/dev/null
  done
  test "$(psql -XqAt -d grouper -c "
    SET ROLE svc_backstage; SELECT id FROM grouper.portal_workflow_notifications")" = 1
  for db in keycloak scim grouper backstage; do
    row=$(psql -XqAt -v ON_ERROR_STOP=1 -d "$db" -c "
      SET ROLE svc_$db;
      SELECT pg_get_userbyid(datdba), pg_encoding_to_char(encoding), datctype, datcollate,
             nspname, pg_get_userbyid(nspowner)
      FROM pg_database JOIN pg_namespace ON nspname = datname
      WHERE datname = current_database()")
    printf "%s\n" "$row"
    test "$row" = "svc_$db|UTF8|C.UTF-8|C|$db|svc_$db"
  done
  test "$(psql -XAt -c "SELECT count(*) FROM pg_db_role_setting
    WHERE EXISTS (SELECT FROM unnest(setconfig) AS setting WHERE setting LIKE \$\$search_path=%\$\$)")" = 0
' <postgres/mounts/init-db.sql
