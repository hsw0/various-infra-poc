\connect scim
BEGIN;
SET LOCAL ROLE svc_scim;
\getenv proposed SCIM_PROPOSAL

-- Workspace registration belongs to the bundled simulator, not to its SCIM clients.
CREATE TEMP TABLE proposal ON COMMIT DROP AS
SELECT * FROM jsonb_to_recordset(:'proposed'::jsonb)
  AS d(service varchar(126), workspace_id uuid, label varchar(255));

DO $$
BEGIN
  IF EXISTS (
    SELECT FROM proposal c JOIN ext.portal_directories d USING (service)
    LEFT JOIN scim.workspaces w ON w.id = d.workspace_id
    WHERE d.workspace_id <> c.workspace_id OR w.id IS NULL
  ) OR EXISTS (
    SELECT FROM proposal c JOIN ext.portal_directories d ON d.service <> c.service
    WHERE d.workspace_id = c.workspace_id OR lower(trim(d.label)) = lower(trim(c.label))
  ) OR EXISTS (
    SELECT FROM proposal c JOIN scim.workspaces w ON w.id = c.workspace_id OR
      (w.created_by_username = 'admin@example.org' AND lower(trim(w.name)) = lower(trim(c.label)))
    WHERE NOT EXISTS (SELECT FROM ext.portal_directories d
      WHERE d.service = c.service AND d.workspace_id = w.id)
  ) THEN
    RAISE EXCEPTION 'Check the registered SCIM workspace ID and name before promoting the catalog';
  END IF;
END $$;
COMMIT;
