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
  for db in keycloak; do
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
