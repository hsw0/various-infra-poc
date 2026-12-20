#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
engine=${CONTAINER_ENGINE:-$PWD/scripts/k8s/engine.py}
kube() { "$engine" kubectl -n poc-datastore "$@"; }
export POSTGRES_PASSWORD LICENSE_DATABASE_PASSWORD GROUPER_DATABASE_PASSWORD
POSTGRES_PASSWORD=$(openssl rand -hex 24)
LICENSE_DATABASE_PASSWORD=$(openssl rand -hex 24)
GROUPER_DATABASE_PASSWORD=$(openssl rand -hex 24)
# Add a fifth, hyphenated service to detect hidden lists of supported directories.
export SCIM_DIRECTORIES
SCIM_DIRECTORIES=$(jq -nc '[
  ["aws","IAM Identity Center"], ["chatgpt","ChatGPT Enterprise"], ["slack","Slack"],
  ["figma","Figma"], ["test-forecast","Forecast"]
] | to_entries | map({
  service:.value[0], label:.value[1], token_hash: ((.key|tostring) * 64),
  workspace_id: ("10000000-0000-4000-8000-00000000000" + (.key|tostring))
})')

# A disposable Pod owns both processes. It uses no application credentials,
# service account token, published port, persistent storage or Service selector.
cluster=$(python3 - <<'PY' | kube create -f - -o name
import json
import os
from pathlib import Path

images = json.loads(Path("local/codex-cloud/k3s-lab.json").read_text())["images"]
credentials = {k: os.environ[k] for k in ("LICENSE_DATABASE_PASSWORD", "GROUPER_DATABASE_PASSWORD")}


def container(name, image, env, **options):
    return dict(name=name, image=images[image], imagePullPolicy="Never",
                env=[dict(name=k, value=v) for k, v in env.items()], **options)


postgres = container("postgres", "postgres", dict(
    credentials, POSTGRES_PASSWORD=os.environ["POSTGRES_PASSWORD"],
    POSTGRES_INITDB_ARGS="--locale=C --lc-collate=C.UTF-8 --encoding=UTF8 --auth-host=scram-sha-256",
    SCIM_DIRECTORIES=os.environ["SCIM_DIRECTORIES"]),
    securityContext=dict(runAsUser=999, runAsGroup=999),
    args=["-c", "listen_addresses=127.0.0.1"])
java = container("java", "grouper-web", dict(
    credentials, TEST_DB_ADMIN_PASSWORD=os.environ["POSTGRES_PASSWORD"],
    TEST_JDBC_URL="jdbc:postgresql://127.0.0.1:5432/ledger"), command=["sleep", "infinity"])
print(json.dumps(dict(apiVersion="v1", kind="Pod", metadata=dict(generateName="postgres-test-"),
                      spec=dict(automountServiceAccountToken=False, restartPolicy="Never",
                                terminationGracePeriodSeconds=3, containers=[postgres, java]))))
PY
)
trap 'kube delete "$cluster" --ignore-not-found --timeout=60s >/dev/null' EXIT
kube wait --for=condition=Ready "$cluster" --timeout=90s

# Test the checkout against the same PostgreSQL and Java runtime as the stack.
# shellcheck disable=SC2016
tar -cf - postgres/mounts/*.sql postgres/mounts/scim/{check.sql,init.sql,schema/sql/*.sql} \
  test/{licenses,workflow-notifications,seat-requests}.sql |
  kube exec -i "$cluster" -c postgres -- sh -eu -c '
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
  # SCIM tables and the simulator registry are private to the simulator.
  test "$(psql -XqAt -v ON_ERROR_STOP=1 -d scim -c "
    SET ROLE svc_grouper;
    SELECT has_database_privilege(current_user, current_database(), \$\$CONNECT\$\$),
           has_schema_privilege(current_user, \$\$scim\$\$, \$\$USAGE\$\$),
           has_schema_privilege(current_user, \$\$ext\$\$, \$\$USAGE\$\$),
           has_any_column_privilege(current_user, (SELECT oid FROM pg_class WHERE relname = \$\$portal_directories\$\$),
             \$\$SELECT\$\$)")" = "f|f|f|f"
  SCIM_PROPOSAL=$SCIM_DIRECTORIES psql -X -v ON_ERROR_STOP=1 -f "$sql/scim/check.sql" >/dev/null
  for transform in "s/10000000-/20000000-/g" "s/test-forecast/unrelated/g" "s/Forecast/Custom ChatGPT/g"; do
    if SCIM_PROPOSAL=$(printf "%s" "$SCIM_DIRECTORIES" | sed "$transform") \
      psql -X -v ON_ERROR_STOP=1 -f "$sql/scim/check.sql" >check.log 2>&1; then
      echo "Conflicting workspace accepted" >&2
      exit 1
    fi
    grep -q "Check the registered SCIM workspace" check.log
  done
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

webinf=/opt/grouper/grouperWebapp/WEB-INF
kube exec -i "$cluster" -c java -- /usr/bin/java -cp "$webinf/classes:$webinf/lib/*" groovy.ui.GroovyMain \
  -e 'evaluate(System.in.getText("UTF-8"))' <test/seat-ledger.groovy
