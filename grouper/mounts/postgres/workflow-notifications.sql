\connect grouper
BEGIN;
SET LOCAL ROLE svc_grouper;
-- Use the same Grouper records for the inbox, personal history and notifications.
CREATE OR REPLACE VIEW ext.portal_workflow_applications AS
WITH workflow AS (
  SELECT group_name, attribute_assign_id1 AS id,
    max(value_string) FILTER (WHERE attribute_def_name_name2 = 'etc:workflow:workflowInstanceLog')::jsonb AS log,
    max(value_string) FILTER (WHERE attribute_def_name_name2 = 'etc:workflow:workflowInstanceParamValue0')::jsonb->>'paramValue' AS reason,
    max(value_string) FILTER (WHERE attribute_def_name_name2 = 'etc:workflow:workflowInstanceParamValue1')::jsonb->>'paramValue' AS decision_reason,
    max(value_string) FILTER (WHERE attribute_def_name_name2 = 'etc:workflow:workflowInstanceState') AS state,
    max(value_string) FILTER (WHERE attribute_def_name_name2 = 'etc:workflow:workflowInstanceLastEmailedState') AS mailed,
    max(value_string) FILTER (WHERE attribute_def_name_name2 = 'etc:workflow:workflowInstanceConfigMarkerAssignmentId') AS config
  FROM grouper.grouper_aval_asn_asn_group_v
  WHERE enabled2 = 'T' AND group_name LIKE 'access:%'
    AND attribute_def_name_name2 IN ('etc:workflow:workflowInstanceLog', 'etc:workflow:workflowInstanceState',
      'etc:workflow:workflowInstanceParamValue0', 'etc:workflow:workflowInstanceParamValue1',
      'etc:workflow:workflowInstanceLastEmailedState', 'etc:workflow:workflowInstanceConfigMarkerAssignmentId')
  GROUP BY group_name, attribute_assign_id1
)
SELECT w.group_name, w.id, w.log, w.reason, w.decision_reason, w.state, w.config,
  submitted->>'subjectId' AS applicant,
  state = 'complete' AND (mailed IS DISTINCT FROM 'complete'
    OR NOT (w.log->'logEntries' @> '[{"action":"addedSubjectToGroup"}]')) AS applying,
  (submitted->>'millisSince1970')::bigint AS submitted_at
FROM workflow w, jsonb_array_elements(w.log->'logEntries') submitted
WHERE submitted->>'action' = 'initiate' AND submitted->>'subjectSourceId' = 'ad';

-- The list API and notifications need the same live settings. Never pick a value
-- from conflicting assignments. Writes use Grouper's complete workflow configuration.
CREATE OR REPLACE VIEW ext.portal_workflow_forms AS
SELECT attribute_assign_id1 AS config, group_name,
  max(value_string) FILTER (WHERE attribute_def_name_name2 = 'etc:workflow:workflowConfigId') AS form_id,
  max(value_string) FILTER (WHERE attribute_def_name_name2 = 'etc:workflow:workflowConfigName') AS workflow_name,
  max(value_string) FILTER (WHERE attribute_def_name_name2 = 'etc:workflow:workflowConfigDescription') AS description,
  max(value_string) FILTER (WHERE attribute_def_name_name2 = 'etc:workflow:workflowConfigEnabled') AS enabled,
  max(value_string) FILTER (WHERE attribute_def_name_name2 = 'etc:workflow:workflowConfigApprovals') AS approvals
FROM grouper.grouper_aval_asn_asn_group_v
WHERE enabled2 = 'T' AND attribute_def_name_name1 = 'etc:workflow:workflowConfigMarker'
  AND attribute_def_name_name2 IN (
    'etc:workflow:workflowConfigId', 'etc:workflow:workflowConfigName', 'etc:workflow:workflowConfigDescription',
    'etc:workflow:workflowConfigEnabled', 'etc:workflow:workflowConfigApprovals')
GROUP BY attribute_assign_id1, group_name
HAVING count(*) = count(DISTINCT attribute_def_name_name2);

-- Count each employee once, even when multiple group paths confer the same role.
-- Native manager-based forms use admins and updaters instead of an approval group.
CREATE OR REPLACE VIEW ext.portal_reviewers AS
SELECT assignment.*, count(*) OVER (PARTITION BY group_id) = 1 AS sole
FROM (
  SELECT DISTINCT m.group_id, m.group_name, m.subject_id, m.list_name <> 'members' AS managers
  FROM grouper.grouper_memberships_lw_v m
  JOIN ext.portal_employees e USING (subject_id)
  WHERE m.subject_source = 'ad' AND (
    (m.group_name LIKE 'app:approvers:%' AND m.list_name = 'members')
    OR (m.group_name LIKE 'access:%' AND m.list_name IN ('admins', 'updaters')))
) assignment;

-- Use the live approval stage for both decision authorization and request notifications.
CREATE OR REPLACE VIEW ext.portal_pending_workflow_approvers AS
SELECT DISTINCT a.id, a.group_name, a.config, m.subject_id AS approver
FROM ext.portal_workflow_applications a
JOIN ext.portal_workflow_forms c USING (config, group_name)
CROSS JOIN LATERAL jsonb_array_elements(c.approvals::jsonb->'states') stage
JOIN ext.portal_reviewers m ON m.group_id = CASE WHEN m.managers
  THEN stage->>'approverManagersOfGroupId' ELSE stage->>'approverGroupId' END
WHERE a.state = 'groupManager' AND stage->>'stateName' = a.state
  AND (m.sole OR m.subject_id <> a.applicant);

-- The inbox, decisions and notifications share the current approvers for each seat request.
-- Membership in app:license:operators only grants access to assignment tools.
CREATE OR REPLACE VIEW ext.portal_pending_seat_approvers AS
SELECT DISTINCT r.id, r.service, m.subject_id AS approver
FROM ext.portal_seat_requests r
JOIN ext.portal_reviewers m ON m.group_name = 'app:approvers:' || r.service || 'Seats'
  AND (m.sole OR m.subject_id <> r.applicant)
WHERE r.state = 'pending';

RESET ROLE;
-- The SCIM profile needs the approval views, but has no notification relay.
SELECT to_regnamespace('relay') IS NOT NULL AS has_relay \gset
\if :has_relay
-- Only open requests follow the current reviewers. A decision between polls
-- produces a result for the applicant without sending an obsolete request.
CREATE OR REPLACE VIEW relay.portal_current_workflow_notifications AS
SELECT id, group_name, 'request'::text AS action, approver AS recipient, config
FROM ext.portal_pending_workflow_approvers
UNION ALL
SELECT DISTINCT a.id, a.group_name, event->>'action', a.applicant, a.config
FROM ext.portal_workflow_applications a, jsonb_array_elements(a.log->'logEntries') event
WHERE event->>'subjectSourceId' = 'ad'
  AND (a.state, event->>'action') IN (('complete', 'approve'), ('rejected', 'disapprove'));

CREATE OR REPLACE VIEW relay.portal_pending_seat_notifications AS
SELECT id, 'app:' || service || ':users' AS group_name, 'request'::text AS action, approver AS recipient
FROM ext.portal_pending_seat_approvers;

CREATE OR REPLACE VIEW relay.portal_workflow_notifications AS
WITH seat_events AS (
  SELECT * FROM relay.portal_pending_seat_notifications
  UNION ALL
  SELECT id, 'app:' || service || ':users',
    CASE state WHEN 'approved' THEN 'approve' ELSE 'disapprove' END, applicant
  FROM ext.portal_seat_requests WHERE state IN ('approved', 'rejected')
), events AS (
  SELECT e.id, e.group_name, e.action, e.recipient, n.workflow_name
  FROM relay.portal_current_workflow_notifications e LEFT JOIN ext.portal_workflow_forms n USING (config, group_name)
  UNION ALL
  SELECT e.*, s.title FROM seat_events e LEFT JOIN ext.portal_seat_products s USING (group_name)
), employees AS (
  -- A delivery needs exactly one current employee in both directions.
  SELECT subject_id, login, count(*) OVER (PARTITION BY subject_id) AS logins,
    count(*) OVER (PARTITION BY login) AS owners
  FROM ext.portal_employees
)
SELECT e.*, p.login AS recipient_login
FROM events e JOIN employees p ON p.subject_id = e.recipient
WHERE p.logins = 1 AND p.owners = 1 AND nullif(btrim(p.login), '') IS NOT NULL;

-- The same request can move between reviewers. Keep one delivery per person and action.
CREATE TABLE IF NOT EXISTS relay.portal_notification_receipts (
  id varchar(126) NOT NULL,
  action varchar(32) NOT NULL,
  recipient varchar(126) NOT NULL,
  sent_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (id, action, recipient)
);
CREATE TABLE IF NOT EXISTS relay.portal_notification_publications (
  id varchar(126) NOT NULL,
  action varchar(32) NOT NULL,
  recipient varchar(126) NOT NULL,
  published_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (id, action, recipient)
);
CREATE OR REPLACE VIEW relay.portal_pending_notifications AS
SELECT e.*, p.published_at
FROM relay.portal_workflow_notifications e
LEFT JOIN relay.portal_notification_receipts r USING (id, action, recipient)
LEFT JOIN relay.portal_notification_publications p USING (id, action, recipient)
-- Leave time for Knative delivery retries before recovering an unacknowledged publication.
WHERE (p.published_at IS NULL OR p.published_at <= now() - interval '15 minutes')
  AND r.id IS NULL;

GRANT SELECT ON relay.portal_workflow_notifications, relay.portal_pending_notifications TO svc_relay;
GRANT SELECT, INSERT ON relay.portal_notification_receipts TO svc_relay;
GRANT SELECT, INSERT, UPDATE (published_at) ON relay.portal_notification_publications TO svc_relay;

\endif
COMMIT;
