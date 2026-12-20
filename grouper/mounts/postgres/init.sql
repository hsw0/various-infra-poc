\getenv app_password GROUPER_DATABASE_PASSWORD
SELECT format('CREATE ROLE svc_grouper LOGIN PASSWORD %L', :'app_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'svc_grouper') \gexec
\getenv license_password LICENSE_DATABASE_PASSWORD
SELECT format('CREATE ROLE svc_license LOGIN PASSWORD %L', :'license_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'svc_license') \gexec
SELECT 'CREATE DATABASE grouper OWNER svc_grouper TEMPLATE template0
  ENCODING ''UTF8'' LC_CTYPE ''C.UTF-8'' LC_COLLATE ''C'''
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'grouper') \gexec

\connect grouper
REVOKE CONNECT ON DATABASE grouper FROM PUBLIC;
GRANT CONNECT ON DATABASE grouper TO svc_grouper, svc_license;
CREATE SCHEMA IF NOT EXISTS grouper AUTHORIZATION svc_grouper;
CREATE SCHEMA IF NOT EXISTS ext AUTHORIZATION svc_grouper;
