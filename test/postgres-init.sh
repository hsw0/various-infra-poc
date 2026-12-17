#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
engine=${CONTAINER_ENGINE:-docker}
# Start a throwaway cluster with no published port, app credentials or shared volumes.
images=$("$engine" compose config --format json | jq -er '.services | .postgres.image, .["grouper-web"].image')
postgres_image=$(head -n1 <<<"$images")
grouper_image=$(tail -n1 <<<"$images")
export POSTGRES_PASSWORD LICENSE_DATABASE_PASSWORD GROUPER_DATABASE_PASSWORD
POSTGRES_PASSWORD=$(openssl rand -hex 24)
LICENSE_DATABASE_PASSWORD=$(openssl rand -hex 24)
GROUPER_DATABASE_PASSWORD=$(openssl rand -hex 24)
cluster=$("$engine" run --rm -d --network none -e POSTGRES_PASSWORD \
  -e 'POSTGRES_INITDB_ARGS=--locale=C --lc-collate=C.UTF-8 --encoding=UTF8 --auth-host=scram-sha-256' \
  "$postgres_image" -c listen_addresses=127.0.0.1)
trap '"$engine" rm -fv "$cluster" >/dev/null 2>&1 || true' EXIT

# Add a fifth, hyphenated service to detect hidden lists of supported directories.
export SCIM_DIRECTORIES
SCIM_DIRECTORIES=$(jq -nc '[
  ["aws","IAM Identity Center"], ["chatgpt","ChatGPT Enterprise"], ["slack","Slack"],
  ["figma","Figma"], ["test-forecast","Forecast"]
] | to_entries | map({
  service:.value[0], label:.value[1], token_hash: ((.key|tostring) * 64),
  workspace_id: ("10000000-0000-4000-8000-00000000000" + (.key|tostring))
})')

# Test the checkout against the same PostgreSQL and Java runtime as the stack.
# shellcheck disable=SC2016
tar -cf - postgres/mounts/*.sql postgres/mounts/scim/{init.sql,schema/sql/*.sql} \
  test/{licenses,workflow-notifications,seat-requests}.sql |
  "$engine" exec -i --user postgres -e LICENSE_DATABASE_PASSWORD -e GROUPER_DATABASE_PASSWORD -e SCIM_DIRECTORIES "$cluster" sh -eu -c '
  cd "$(mktemp -d)"
  tar -xf -
  sql=$PWD/postgres/mounts
  export PGDATABASE=postgres
  export KC_DB_PASSWORD=kc-test SCIM_DB_PASSWORD=scim-test SCIM_UI_DB_PASSWORD=ui-test BACKSTAGE_DB=portal-test
  # The image starts a temporary socket-only server before accepting TCP connections.
  for attempt in $(seq 1 60); do
    pg_isready -qh 127.0.0.1 && break
    sleep 1
  done
  pg_isready -qh 127.0.0.1
  # A different template1 collation also catches a missing TEMPLATE template0.
  psql -Xq -v ON_ERROR_STOP=1 -v license_sql="$sql/licenses.sql" \
    -v seats_sql="$sql/seat-requests.sql" -v notifications_sql="$sql/workflow-notifications.sql" \
    -v backstage_sql="$sql/backstage.sql" -f "$sql/init-db.sql" -f test/licenses.sql \
    -c "\connect postgres" -c "CREATE DATABASE ledger WITH TEMPLATE grouper OWNER svc_grouper" \
    -f test/workflow-notifications.sql -f test/seat-requests.sql -f "$sql/employment.sql" -f "$sql/employment.sql"
  psql -X -v ON_ERROR_STOP=1 -f "$sql/init-db.sql" >/dev/null
  psql -X -v ON_ERROR_STOP=1 -f "$sql/scim/init.sql" >/dev/null
  expected_names="ChatGPT Enterprise
Figma
Forecast
IAM Identity Center
Slack"
  test "$(psql -XAt -d scim -c "SELECT name FROM scim.workspaces ORDER BY name")" = "$expected_names"
  # Force rotation, then check revocation and workspace identity survive a restart.
  psql -X -v ON_ERROR_STOP=1 -d scim -c "
    UPDATE scim.workspace_tokens SET revoked = true, token_hash = repeat(md5(id::text), 2)" >/dev/null
  psql -X -v ON_ERROR_STOP=1 -f "$sql/scim/init.sql" >/dev/null
  test "$(psql -XAt -d scim -c "
    SELECT count(*) FROM scim.workspace_tokens t
    JOIN ext.portal_directories d ON t.id = d.token_id AND t.workspace_id = d.workspace_id
    WHERE t.revoked AND t.name = \$\$svc_grouper_\$\$ || d.service
      AND t.token_hash = repeat(right(t.workspace_id::text, 1), 64)")" = 5
  # Reject reassignment in either direction between services and workspaces.
  for transform in "s/10000000-/20000000-/g" "s/test-forecast/unrelated/g"; do
    if SCIM_DIRECTORIES=$(printf "%s" "$SCIM_DIRECTORIES" | sed "$transform") \
      psql -X -v ON_ERROR_STOP=1 -f "$sql/scim/init.sql" >check.log 2>&1; then
      echo "Workspace reassignment accepted" >&2
      exit 1
    fi
    grep -q "duplicate key value" check.log
  done
  # Local names survive another initialization and do not affect workspace matching.
  psql -X -v ON_ERROR_STOP=1 -d scim -c "
    UPDATE scim.workspaces SET name = \$\$Custom ChatGPT\$\$ WHERE name = \$\$ChatGPT Enterprise\$\$" >/dev/null
  psql -X -v ON_ERROR_STOP=1 -f "$sql/scim/init.sql" >/dev/null
  test "$(psql -XAt -d scim -c "SELECT name FROM scim.workspaces ORDER BY name")" = "Custom ChatGPT
Figma
Forecast
IAM Identity Center
Slack"
  # Grouper reads the membership view without access to the underlying SCIM tables.
  test "$(psql -XqAt -v ON_ERROR_STOP=1 -d scim -c "
    SET ROLE svc_grouper;
    SELECT has_schema_privilege(current_user, \$\$scim\$\$, \$\$USAGE\$\$),
           has_table_privilege(current_user, \$\$ext.portal_access\$\$, \$\$INSERT,UPDATE,DELETE\$\$),
           has_table_privilege(current_user, \$\$ext.portal_accounts\$\$, \$\$INSERT,UPDATE,DELETE\$\$)")" = "f|f|f"
  # Duplicate group names across all directories. The workspace and access namespace must both match.
  test "$(psql -XqAt -v ON_ERROR_STOP=1 -d scim -c "
    INSERT INTO scim.scim_users (id, workspace_id, user_name, external_id, active, created_at, last_modified)
    SELECT gen_random_uuid(), w.id, CASE WHEN enabled THEN lower(replace(w.name, \$\$ \$\$, \$\$-\$\$)) ELSE \$\$former\$\$ END,
        w.id::text, enabled, now(), now()
      FROM scim.workspaces w CROSS JOIN (VALUES (true), (false)) flags(enabled);
    INSERT INTO scim.scim_groups (id, workspace_id, display_name, created_at, last_modified)
    SELECT gen_random_uuid(), w.id, groups.label, now(), now() FROM scim.workspaces w
      CROSS JOIN (VALUES (\$\$access:aws:Billing\$\$), (\$\$access:figma:Brand\$\$),
        (\$\$access:figma:ProductDesign\$\$), (\$\$access:figma-test:Brand\$\$), (\$\$app:figma:users\$\$),
        (\$\$app:chatgpt:users\$\$), (\$\$access:org:Employee\$\$)) groups(label);
    INSERT INTO scim.scim_group_memberships (id, group_id, workspace_id, member_value, member_type)
    SELECT gen_random_uuid(), g.id, g.workspace_id, u.id, \$\$User\$\$
      FROM scim.scim_groups g JOIN scim.scim_users u USING (workspace_id);
    SET ROLE svc_grouper;
    SELECT count(*) FROM ext.portal_accounts WHERE NOT active AND cardinality(group_names) = 7;
    SELECT count(*) FROM ext.portal_access WHERE NOT active;
    SELECT count(*) FROM ext.portal_access WHERE active AND member_id = (
      SELECT workspace_id::text FROM ext.portal_directories WHERE service = \$\$figma\$\$);
    SELECT login, group_name FROM ext.portal_access WHERE active ORDER BY group_name")" = "5
5
3
iam-identity-center|access:aws:Billing
figma|access:figma:Brand
figma|access:figma:ProductDesign
custom-chatgpt|app:chatgpt:users
figma|app:figma:users"
  psql -X -v ON_ERROR_STOP=1 -f "$sql/backstage.sql" >/dev/null
  psql -X -v ON_ERROR_STOP=1 -f "$sql/seat-requests.sql" >/dev/null
  # Check stored columns, not the result types of SQL expressions and views.
  for db in grouper scim backstage keycloak; do
    # Exclude the system catalogs and PostgreSQL triggers implementing foreign keys.
    test "$(psql -XqAt -v ON_ERROR_STOP=1 -d "$db" -c "
      WITH managed AS (SELECT oid FROM pg_namespace
        WHERE nspname IN (\$\$groups\$\$, \$\$license\$\$, \$\$ext\$\$, \$\$grouper\$\$, \$\$scim\$\$, \$\$backstage\$\$, \$\$keycloak\$\$))
      SELECT (SELECT count(*) FROM pg_proc WHERE pronamespace IN (SELECT oid FROM managed))
           + (SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid
               WHERE NOT t.tgisinternal AND c.relnamespace IN (SELECT oid FROM managed))")" = 0
    test "$(psql -XqAt -v ON_ERROR_STOP=1 -d "$db" -c "
      SELECT count(*) FROM information_schema.columns c JOIN information_schema.tables t
        USING (table_catalog, table_schema, table_name)
      WHERE t.table_type = \$\$BASE TABLE\$\$ AND t.table_schema IN (\$\$scim\$\$, \$\$grouper\$\$, \$\$groups\$\$, \$\$license\$\$, \$\$ext\$\$)
        AND (c.data_type = \$\$text\$\$ OR (c.data_type = \$\$character varying\$\$
          AND (c.character_maximum_length IS NULL OR (t.table_schema <> \$\$scim\$\$
            AND c.column_name ~ \$\$(^id|_id|email|applicant|recipient|reviewer|login)\y\$\$
            AND c.character_maximum_length <> 126))))")" = 0
  done
  test "$(psql -XqAt -v ON_ERROR_STOP=1 -d grouper -c "
    SET ROLE svc_backstage; SELECT count(*) FROM ext.portal_workflow_notifications")" = 0
  test "$(psql -XqAt -d grouper -c "
    SELECT has_schema_privilege(\$\$svc_backstage\$\$, \$\$license\$\$, \$\$USAGE\$\$)")" = f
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
'

export TEST_DB_ADMIN_PASSWORD=$POSTGRES_PASSWORD
webinf=/opt/grouper/grouperWebapp/WEB-INF
"$engine" run --rm -i --network "container:$cluster" --entrypoint /usr/bin/java \
  -e TEST_DB_ADMIN_PASSWORD -e LICENSE_DATABASE_PASSWORD -e GROUPER_DATABASE_PASSWORD \
  -e TEST_JDBC_URL=jdbc:postgresql://127.0.0.1:5432/ledger \
  "$grouper_image" -cp "$webinf/classes:$webinf/lib/*" groovy.ui.GroovyMain \
  -e 'evaluate(System.in.getText("UTF-8"))' <test/seat-ledger.groovy
