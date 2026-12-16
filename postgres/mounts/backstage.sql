\getenv password BACKSTAGE_DB
SELECT format('CREATE ROLE svc_backstage LOGIN PASSWORD %L', :'password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'svc_backstage') \gexec
SELECT 'CREATE DATABASE backstage OWNER svc_backstage TEMPLATE template0
  ENCODING ''UTF8'' LC_CTYPE ''C.UTF-8'' LC_COLLATE ''C'''
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'backstage') \gexec
\connect backstage
CREATE SCHEMA IF NOT EXISTS backstage AUTHORIZATION svc_backstage;
\connect grouper
CREATE SCHEMA IF NOT EXISTS groups AUTHORIZATION svc_backstage;
GRANT USAGE ON SCHEMA grouper TO svc_backstage;
GRANT SELECT ON grouper.portal_workflow_notifications TO svc_backstage;
