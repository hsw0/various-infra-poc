\connect grouper
SET ROLE svc_grouper;
BEGIN;
CREATE OR REPLACE VIEW grouper.portal_current_workflow_notifications AS
WITH workflow AS (
  SELECT group_name, attribute_assign_id1 AS id,
    max(value_string) FILTER (WHERE attribute_def_name_name2 = 'etc:workflow:workflowInstanceLog')::jsonb AS log,
    max(value_string) FILTER (WHERE attribute_def_name_name2 = 'etc:workflow:workflowInstanceState') AS state,
    max(value_string) FILTER (WHERE attribute_def_name_name2 = 'etc:workflow:workflowInstanceConfigMarkerAssignmentId') AS config
  FROM grouper.grouper_aval_asn_asn_group_v
  WHERE enabled2 = 'T' AND group_name LIKE 'access:%'
    AND attribute_def_name_name2 IN ('etc:workflow:workflowInstanceLog', 'etc:workflow:workflowInstanceState',
      'etc:workflow:workflowInstanceConfigMarkerAssignmentId')
  GROUP BY group_name, attribute_assign_id1
), applications AS (
  SELECT w.*, submitted->>'subjectId' AS applicant
  FROM workflow w, jsonb_array_elements(w.log->'logEntries') submitted
  WHERE submitted->>'action' = 'initiate' AND submitted->>'subjectSourceId' = 'ad'
)
SELECT DISTINCT a.id, a.group_name, 'request'::text AS action, m.subject_id AS recipient
FROM applications a
JOIN grouper.grouper_aval_asn_asn_group_v c ON c.attribute_assign_id1 = a.config
  AND c.attribute_def_name_name2 = 'etc:workflow:workflowConfigApprovals' AND c.enabled2 = 'T'
CROSS JOIN LATERAL jsonb_array_elements(c.value_string::jsonb->'states') stage
JOIN grouper.grouper_memberships_lw_v m ON m.group_id = stage->>'approverManagersOfGroupId'
  AND m.list_name IN ('admins', 'updaters') AND m.subject_source = 'ad'
WHERE a.state = 'groupManager' AND stage->>'stateName' = a.state AND m.subject_id <> a.applicant
UNION
SELECT a.id, a.group_name, event->>'action', a.applicant
FROM applications a, jsonb_array_elements(a.log->'logEntries') event
WHERE event->>'action' IN ('approve', 'disapprove') AND event->>'subjectSourceId' = 'ad';

-- Capture the approvers while this step is pending, including decisions between polls.
CREATE TABLE IF NOT EXISTS grouper.portal_approval_requests (
  id text NOT NULL, group_name text NOT NULL, recipient text NOT NULL, PRIMARY KEY (id, recipient)
);
CREATE OR REPLACE FUNCTION grouper.portal_record_approval_request() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
  INSERT INTO grouper.portal_approval_requests
  SELECT e.id, e.group_name, e.recipient FROM grouper.grouper_attribute_assign a
  JOIN grouper.portal_current_workflow_notifications e ON e.id = a.owner_attribute_assign_id
  WHERE a.id = NEW.attribute_assign_id AND e.action = 'request'
  ON CONFLICT DO NOTHING;
  RETURN NULL;
END;
$$;
DROP TRIGGER IF EXISTS portal_approval_request ON grouper.grouper_attribute_assign_value;
CREATE CONSTRAINT TRIGGER portal_approval_request
AFTER INSERT OR UPDATE ON grouper.grouper_attribute_assign_value
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.value_string = 'groupManager')
EXECUTE FUNCTION grouper.portal_record_approval_request();
INSERT INTO grouper.portal_approval_requests
SELECT id, group_name, recipient FROM grouper.portal_current_workflow_notifications WHERE action = 'request'
ON CONFLICT DO NOTHING;
CREATE OR REPLACE VIEW grouper.portal_workflow_notifications AS
SELECT id, group_name, 'request'::text AS action, recipient FROM grouper.portal_approval_requests
UNION SELECT * FROM grouper.portal_current_workflow_notifications;
COMMIT;
