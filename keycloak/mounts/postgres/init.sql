\getenv keycloak_password KC_DB_PASSWORD
SELECT format('CREATE ROLE svc_keycloak LOGIN PASSWORD %L', :'keycloak_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'svc_keycloak') \gexec
SELECT 'CREATE DATABASE keycloak OWNER svc_keycloak TEMPLATE template0
  ENCODING ''UTF8'' LC_CTYPE ''C.UTF-8'' LC_COLLATE ''C'''
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'keycloak') \gexec

\connect keycloak
CREATE SCHEMA IF NOT EXISTS keycloak AUTHORIZATION svc_keycloak;
