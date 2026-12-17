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
\getenv token_hash SCIM_TOKEN_HASH
\getenv workos_token_hash SCIM_WORKOS_TOKEN_HASH
GRANT USAGE ON SCHEMA scim TO svc_scim_ui;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA scim TO svc_scim_ui;

UPDATE workspaces SET name = 'IAM Identity Center', updated_at = now()
WHERE id = 'c3c2b806-418b-4e41-8643-02427334327c' AND name = 'Grouper PoC';

INSERT INTO workspaces (id, name, created_by_username, created_at, updated_at)
VALUES ('c3c2b806-418b-4e41-8643-02427334327c', 'IAM Identity Center', 'admin@example.org', now(), now()),
       ('164c630f-4f2a-45e3-914f-e2b77be139a5', 'WorkOS', 'admin@example.org', now(), now())
ON CONFLICT (id) DO NOTHING;

INSERT INTO workspace_tokens (id, workspace_id, token_hash, name, revoked, created_at, updated_at)
VALUES ('6ed3fe1b-3748-4349-b425-79dd2d0e0177', 'c3c2b806-418b-4e41-8643-02427334327c',
        :'token_hash', 'svc_grouper', false, now(), now()),
       ('2fe4f804-20fd-47d7-a94a-15253a3305d3', '164c630f-4f2a-45e3-914f-e2b77be139a5',
        :'workos_token_hash', 'svc_grouper_workos', false, now(), now())
ON CONFLICT (id) DO UPDATE SET token_hash = excluded.token_hash, updated_at = excluded.updated_at
WHERE workspace_tokens.token_hash IS DISTINCT FROM excluded.token_hash;
COMMIT;
