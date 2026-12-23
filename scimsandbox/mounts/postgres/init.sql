\getenv scim_password SCIM_DB_PASSWORD
SELECT format('CREATE ROLE svc_scim LOGIN PASSWORD %L', :'scim_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'svc_scim') \gexec
SELECT 'CREATE DATABASE scim OWNER svc_scim TEMPLATE template0
  ENCODING ''UTF8'' LC_CTYPE ''C.UTF-8'' LC_COLLATE ''C'''
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'scim') \gexec
\getenv scim_ui_password SCIM_UI_DB_PASSWORD
SELECT format('CREATE ROLE svc_scim_ui LOGIN PASSWORD %L', :'scim_ui_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'svc_scim_ui') \gexec

\connect scim
REVOKE CONNECT ON DATABASE scim FROM PUBLIC;
GRANT CONNECT ON DATABASE scim TO svc_scim, svc_scim_ui;
CREATE SCHEMA IF NOT EXISTS scim AUTHORIZATION svc_scim;
CREATE SCHEMA IF NOT EXISTS ext AUTHORIZATION svc_scim;

SET ROLE svc_scim;
BEGIN;
SET LOCAL search_path = scim;
-- The five migrations below are committed as one transaction.
SELECT to_regclass('scim.workspaces') IS NULL AS new_schema \gset
\if :new_schema
\ir schema/sql/V1__init_common_schema.sql
\ir schema/sql/V2__alter_request_path_to_text.sql
\ir schema/sql/V3__add_case_insensitive_user_name_unique_index.sql
\ir schema/sql/V4__create_scim_async_events.sql
\ir schema/sql/V5__security_integrity_constraints.sql
-- Keep the upstream migration files intact and bound the local simulator's
-- request and event columns after applying the pinned release.
ALTER TABLE scim_request_logs
  ALTER COLUMN request_path TYPE varchar(65536),
  ALTER COLUMN request_body TYPE varchar(10485760),
  ALTER COLUMN response_body TYPE varchar(10485760);
ALTER TABLE scim_async_events ALTER COLUMN set_payload TYPE varchar(10485760);
\endif
\getenv directories SCIM_DIRECTORIES
GRANT USAGE ON SCHEMA scim TO svc_scim_ui;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA scim TO svc_scim_ui;

-- Pin workspace and token IDs to a service, even after it leaves the catalog.
-- Reuse is allowed only for the same service and the same workspace.
CREATE TABLE IF NOT EXISTS ext.portal_directories (
  service varchar(126) PRIMARY KEY,
  workspace_id uuid NOT NULL UNIQUE,
  label varchar(255) NOT NULL,
  token_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid()
);
CREATE TEMP TABLE directories ON COMMIT DROP AS
SELECT * FROM jsonb_to_recordset(:'directories'::jsonb)
  AS d(service varchar(126), workspace_id uuid, label varchar(255), token_hash varchar(64));
WITH added AS (
  INSERT INTO ext.portal_directories (service, workspace_id, label)
  SELECT service, workspace_id, label FROM directories d
  WHERE NOT EXISTS (SELECT FROM ext.portal_directories p
    WHERE p.service = d.service AND p.workspace_id = d.workspace_id)
  RETURNING workspace_id, label
)
INSERT INTO workspaces (id, name, created_by_username, created_at, updated_at)
SELECT workspace_id, label, 'admin@example.org', now(), now() FROM added;

-- Rotation must never reactivate a revoked token or change a workspace's local name.
INSERT INTO workspace_tokens (id, workspace_id, token_hash, name, revoked, created_at, updated_at)
SELECT p.token_id, p.workspace_id, d.token_hash, 'svc_grouper_' || p.service, false, now(), now()
FROM ext.portal_directories p JOIN directories d USING (service, workspace_id)
ON CONFLICT (id) DO UPDATE SET token_hash = excluded.token_hash, updated_at = excluded.updated_at
WHERE workspace_tokens.token_hash IS DISTINCT FROM excluded.token_hash;

-- Retire the old cross-service grants on existing lab volumes.
REVOKE USAGE ON SCHEMA ext FROM svc_grouper;
REVOKE SELECT (service, workspace_id, label) ON ext.portal_directories FROM svc_grouper;
DROP VIEW IF EXISTS ext.portal_access, ext.portal_accounts, ext.portal_workspace_names;
COMMIT;
