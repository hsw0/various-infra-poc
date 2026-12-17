\connect scim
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

-- The seed checks a proposed ID and the local admin's unique workspace names before promotion.
CREATE OR REPLACE VIEW ext.portal_workspace_names AS
SELECT id, CASE WHEN created_by_username = 'admin@example.org' THEN name END AS name FROM workspaces;

-- Retain inactive users for retirement checks. Grouper filters the workspace's own
-- namespace against the published permissions and budget groups.
CREATE OR REPLACE VIEW ext.portal_access AS
SELECT u.user_name AS login, g.display_name AS group_name, u.active, u.external_id AS member_id
FROM scim_users u
JOIN scim_group_memberships m ON (m.workspace_id, m.member_value) = (u.workspace_id, u.id)
JOIN scim_groups g ON (g.workspace_id, g.id) = (m.workspace_id, m.group_id)
JOIN ext.portal_directories d ON d.workspace_id = g.workspace_id
WHERE g.display_name = 'app:' || d.service || ':users'
   OR g.display_name LIKE 'access:' || d.service || ':%';
-- Look up existing accounts even after their last group has been removed.
-- Changes still go through SCIM PATCH, never through writes to provider tables.
CREATE OR REPLACE VIEW ext.portal_accounts AS
SELECT d.service, d.workspace_id::text AS workspace, u.user_name AS login, u.id::text AS user_id,
  u.external_id AS member_id, u.active, ARRAY(
    SELECT g.display_name FROM scim_group_memberships m
    JOIN scim_groups g ON (g.workspace_id, g.id) = (m.workspace_id, m.group_id)
    WHERE m.workspace_id = u.workspace_id AND m.member_value = u.id
    ORDER BY g.display_name
  ) AS group_names
FROM scim_users u JOIN ext.portal_directories d USING (workspace_id);
GRANT USAGE ON SCHEMA ext TO svc_grouper;
GRANT SELECT ON ext.portal_access, ext.portal_accounts, ext.portal_workspace_names TO svc_grouper;
GRANT SELECT (service, workspace_id, label) ON ext.portal_directories TO svc_grouper;
COMMIT;
