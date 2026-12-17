\getenv app_password GROUPER_DATABASE_PASSWORD
SELECT format('CREATE ROLE svc_grouper LOGIN PASSWORD %L', :'app_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'svc_grouper') \gexec
\getenv license_password LICENSE_DATABASE_PASSWORD
SELECT format('CREATE ROLE svc_license LOGIN PASSWORD %L', :'license_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'svc_license') \gexec
SELECT 'CREATE DATABASE grouper OWNER svc_grouper TEMPLATE template0
  ENCODING ''UTF8'' LC_CTYPE ''C.UTF-8'' LC_COLLATE ''C'''
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'grouper') \gexec
\getenv keycloak_password KC_DB_PASSWORD
SELECT format('CREATE ROLE svc_keycloak LOGIN PASSWORD %L', :'keycloak_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'svc_keycloak') \gexec
SELECT 'CREATE DATABASE keycloak OWNER svc_keycloak TEMPLATE template0
  ENCODING ''UTF8'' LC_CTYPE ''C.UTF-8'' LC_COLLATE ''C'''
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'keycloak') \gexec
\getenv scim_password SCIM_DB_PASSWORD
SELECT format('CREATE ROLE svc_scim LOGIN PASSWORD %L', :'scim_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'svc_scim') \gexec
SELECT 'CREATE DATABASE scim OWNER svc_scim TEMPLATE template0
  ENCODING ''UTF8'' LC_CTYPE ''C.UTF-8'' LC_COLLATE ''C'''
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'scim') \gexec
\getenv scim_ui_password SCIM_UI_DB_PASSWORD
SELECT format('CREATE ROLE svc_scim_ui LOGIN PASSWORD %L', :'scim_ui_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'svc_scim_ui') \gexec

\connect keycloak
CREATE SCHEMA IF NOT EXISTS keycloak AUTHORIZATION svc_keycloak;

\connect scim
CREATE SCHEMA IF NOT EXISTS scim AUTHORIZATION svc_scim;
CREATE SCHEMA IF NOT EXISTS ext AUTHORIZATION svc_scim;

\connect grouper
CREATE SCHEMA IF NOT EXISTS grouper AUTHORIZATION svc_grouper;
CREATE SCHEMA IF NOT EXISTS ext AUTHORIZATION svc_grouper;
