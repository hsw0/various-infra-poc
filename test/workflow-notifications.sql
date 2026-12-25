-- Install the real notification views in postgres-init.sh's disposable Grouper schema.
\set ON_ERROR_STOP on
\connect grouper
ALTER TABLE grouper.grouper_memberships_lw_v ADD COLUMN group_id varchar(126);
GRANT SELECT ON grouper.grouper_memberships_lw_v TO svc_grouper;
SET ROLE svc_grouper;
CREATE TABLE grouper.grouper_attribute_assign (
  id varchar(126) PRIMARY KEY, owner_attribute_assign_id varchar(126),
  group_name varchar(512), kind varchar(126), enabled varchar(1) DEFAULT 'T'
);
CREATE TABLE grouper.grouper_attribute_assign_value (attribute_assign_id varchar(126) PRIMARY KEY, value_string varchar(65536));
CREATE VIEW grouper.grouper_aval_asn_asn_group_v AS
SELECT a.group_name, a.owner_attribute_assign_id AS attribute_assign_id1,
  CASE WHEN a.kind LIKE 'workflowConfig%' THEN 'etc:workflow:workflowConfigMarker'
       ELSE 'etc:workflow:workflowInstanceMarker' END AS attribute_def_name_name1,
  'etc:workflow:' || a.kind AS attribute_def_name_name2, v.value_string, a.enabled AS enabled2
FROM grouper.grouper_attribute_assign a
JOIN grouper.grouper_attribute_assign_value v ON v.attribute_assign_id = a.id;
RESET ROLE;
\i :seats_sql
-- Start with SCIM alone, then add the portal to the same database.
\i :notifications_sql
DO $$ BEGIN
  ASSERT to_regclass('ext.portal_workflow_applications') IS NOT NULL;
  ASSERT to_regnamespace('relay') IS NULL;
END $$;
\connect postgres
\i :relay_sql
\i :notifications_sql
\i :backstage_sql
\connect grouper
\i :notifications_sql
DO $$
BEGIN
  ASSERT NOT has_database_privilege('svc_backstage', 'grouper', 'CONNECT');
  ASSERT NOT has_schema_privilege('svc_backstage', 'ext', 'USAGE');
  ASSERT to_regclass('ext.portal_notification_receipts') IS NULL;
  ASSERT NOT has_table_privilege('svc_backstage', 'relay.portal_workflow_notifications', 'SELECT');
  ASSERT NOT has_table_privilege('svc_backstage', 'relay.portal_notification_receipts', 'SELECT,INSERT');
  ASSERT NOT has_any_column_privilege('svc_relay', 'relay.portal_notification_receipts', 'UPDATE');
  ASSERT has_table_privilege('svc_relay', 'relay.portal_notification_publications', 'INSERT');
  ASSERT has_column_privilege('svc_relay', 'relay.portal_notification_publications', 'published_at', 'UPDATE');
  ASSERT NOT has_table_privilege('svc_relay', 'ext.portal_seat_requests', 'SELECT');
END
$$;

BEGIN;
SET LOCAL plpgsql.check_asserts = on;
SET LOCAL search_path = pg_catalog, relay, ext, grouper;
\set wf_minji '00000000-0000-4000-8000-000000000001'
\set wf_bob '00000000-0000-4000-8000-000000000002'
\set wf_hana '00000000-0000-4000-8000-000000000003'
\set wf_daniel '00000000-0000-4000-8000-000000000004'
\set wf_sofia '00000000-0000-4000-8000-000000000005'
\set wf_maya '00000000-0000-4000-8000-000000000006'
\set wf_jisoo '00000000-0000-4000-8000-000000000007'
\set wf_new '00000000-0000-4000-8000-000000000008'
INSERT INTO grouper_members (id, subject_id, subject_identifier2) VALUES
  ('wf-minji', :'wf_minji', 'minji.kim'), ('wf-bob', :'wf_bob', 'BOB'),
  ('wf-hana', :'wf_hana', 'hana.lee'), ('wf-daniel', :'wf_daniel', 'daniel.cho'),
  ('wf-sofia', :'wf_sofia', 'sofia.chen'), ('wf-maya', :'wf_maya', 'maya.patel'),
  ('wf-jisoo', :'wf_jisoo', 'jisoo.han'), ('wf-new', :'wf_new', 'new.hire');
INSERT INTO grouper_memberships_lw_v
SELECT 'access:org:Employee', 'members', 'ad', subject_id, 'employee' FROM grouper_members WHERE id LIKE 'wf-%';
UPDATE grouper_memberships_lw_v SET subject_id = :'wf_bob' WHERE subject_id = 'bob';
INSERT INTO grouper_memberships_lw_v VALUES
  -- Bob is an assignment operator in test/licenses.sql. Neither that role nor group
  -- management grants seat approvals. Duplicate memberships must yield one message.
  ('app:approvers:chatgptSeats','members','ad',:'wf_hana','chatgpt-review'),
  ('app:approvers:chatgptSeats','members','ad',:'wf_hana','chatgpt-review'),
  ('app:approvers:chatgptSeats','members','ad',:'wf_minji','chatgpt-review'),
  ('app:approvers:chatgptSeats','members','other','alice','chatgpt-review'),
  ('app:approvers:figmaSeats','members','ad',:'wf_daniel','figma-review'),
  ('app:approvers:figmaSeats','members','ad',:'wf_daniel','figma-review'),
  ('app:approvers:figmaSeats','members','ad',:'wf_minji','figma-review'),
  ('app:approvers:figmaSeats','updaters','ad',:'wf_bob','figma-review'),
  ('access:VPN','admins','ad',:'wf_bob','vpn'),
  ('access:VPN','updaters','ad',:'wf_bob','vpn'),
  ('access:VPN','admins','ad',:'wf_minji','vpn'),
  ('app:approvers:awsOperations','members','ad',:'wf_sofia','aws-review'),
  ('app:approvers:awsOperations','members','other','alice','aws-review');

INSERT INTO grouper_attribute_assign VALUES
  ('v-state','vpn','access:VPN','workflowInstanceState'),
  ('v-mailed','vpn','access:VPN','workflowInstanceLastEmailedState'),
  ('v-notes','vpn','access:VPN','workflowInstanceParamValue0'),
  ('m-comment','vpn-mobile','access:VPN','workflowInstanceParamValue1'),
  ('v-config','vpn','access:VPN','workflowInstanceConfigMarkerAssignmentId'),
  ('v-log','vpn','access:VPN','workflowInstanceLog'),
  ('v-rules','cfg-v','access:VPN','workflowConfigApprovals'),
  ('v-name','cfg-v','access:VPN','workflowConfigName'),
  -- A second employee's request was already decided before the first poll.
  ('q-state','quick','access:VPN','workflowInstanceState'),
  ('q-mailed','quick','access:VPN','workflowInstanceLastEmailedState'),
  ('q-config','quick','access:VPN','workflowInstanceConfigMarkerAssignmentId'),
  ('q-log','quick','access:VPN','workflowInstanceLog'),
  -- Two forms on one group have different titles and approvers.
  ('m-state','vpn-mobile','access:VPN','workflowInstanceState'),
  ('m-config','vpn-mobile','access:VPN','workflowInstanceConfigMarkerAssignmentId'),
  ('m-log','vpn-mobile','access:VPN','workflowInstanceLog'),
  ('m-rules','cfg-m','access:VPN','workflowConfigApprovals'),
  ('m-name','cfg-m','access:VPN','workflowConfigName'),
  ('a-state','aws','access:aws:Operations','workflowInstanceState'),
  ('a-config','aws','access:aws:Operations','workflowInstanceConfigMarkerAssignmentId'),
  ('a-log','aws','access:aws:Operations','workflowInstanceLog'),
  ('a-rules','cfg-a','access:aws:Operations','workflowConfigApprovals');
INSERT INTO grouper_attribute_assign VALUES ('m-old','cfg-m','access:VPN','workflowConfigName','F');
INSERT INTO grouper_attribute_assign_value VALUES
  ('v-state','groupManager'), ('v-config','cfg-v'),
  ('v-notes','{"paramValue":"재택근무"}'), ('m-comment','{"paramValue":"출장 일정을 확인해 주세요."}'),
  ('v-log',format('{"logEntries":[{"action":"initiate","subjectSourceId":"ad","subjectId":"%s"}]}', :'wf_minji')),
  ('v-rules','{"states":[{"stateName":"groupManager","approverManagersOfGroupId":"vpn"}]}'),
  ('v-name','재택근무용 원격 접속'),
  ('q-state','complete'), ('q-config','cfg-v'),
  ('q-log',format('{"logEntries":[{"action":"initiate","subjectSourceId":"ad","subjectId":"%s"},
    {"action":"approve","subjectSourceId":"ad","subjectId":"%s"}]}', :'wf_maya', :'wf_bob')),
  ('m-state','groupManager'), ('m-config','cfg-m'),
  ('m-log',format('{"logEntries":[{"action":"initiate","subjectSourceId":"ad","subjectId":"%s"}]}', :'wf_minji')),
  ('m-rules','{"states":[{"stateName":"groupManager","approverGroupId":"aws-review"}]}'),
  ('m-name','출장용 원격 접속'), ('m-old','폐기한 신청서'),
  ('a-state','groupManager'), ('a-config','cfg-a'),
  ('a-log',format('{"logEntries":[{"action":"initiate","subjectSourceId":"ad","subjectId":"%s"}]}', :'wf_minji')),
  ('a-rules','{"states":[{"stateName":"groupManager","approverGroupId":"aws-review"}]}');
SET CONSTRAINTS ALL IMMEDIATE;

-- Two forms can share one group. A disabled attribute must not hide the current
-- title, and an ambiguous active setting must not supply an arbitrary title.
DO $$
BEGIN
  ASSERT (SELECT count(*) FROM portal_workflow_forms WHERE group_name = 'access:VPN') = 2;
  ASSERT (SELECT workflow_name FROM portal_workflow_forms WHERE config = 'cfg-m') = '출장용 원격 접속';
  UPDATE grouper_attribute_assign SET enabled = 'T' WHERE id = 'm-old';
  ASSERT NOT EXISTS (SELECT FROM portal_workflow_forms WHERE config = 'cfg-m');
  ASSERT EXISTS (SELECT FROM portal_workflow_forms WHERE config = 'cfg-v');
  UPDATE grouper_attribute_assign SET enabled = 'F' WHERE id = 'm-old';
END $$;

-- Handover before the first poll. Neither open workflow should notify Sofia.
SET LOCAL ROLE NONE;
SAVEPOINT sole_reviewer;
UPDATE grouper_memberships_lw_v SET subject_id = :'wf_minji' WHERE group_id = 'aws-review' AND subject_source = 'ad';
DO $$
BEGIN
  ASSERT (SELECT array_agg(recipient_login::text) FROM portal_workflow_notifications WHERE id = 'aws')
    = ARRAY['minji.kim'];
END $$;
ROLLBACK TO sole_reviewer;
RELEASE SAVEPOINT sole_reviewer;
UPDATE grouper_memberships_lw_v SET subject_id = :'wf_jisoo'
  WHERE group_id = 'aws-review' AND subject_id = :'wf_sofia';
SET LOCAL ROLE svc_grouper;

-- A seat approval and a cancellation also finish before the first poll.
INSERT INTO portal_seat_requests (id, service, applicant, display_name, seat, cents, reason, previous) VALUES
  ('fast','chatgpt',:'wf_minji','김민지','Enterprise',3000,'인터뷰 분석','{}'),
  ('transfer','figma',:'wf_minji','김민지','Dev',1500,'디자인 검토','{}');
UPDATE portal_seat_requests SET state = 'approved', reviewer = :'wf_hana', decided_at = now() WHERE id = 'fast';
INSERT INTO portal_seat_requests (id, service, applicant, display_name, seat, cents, reason, previous)
  VALUES ('cancel','chatgpt',:'wf_minji','김민지','Return',0,'분석 종료','{"seat":"Enterprise","cents":3000}');
UPDATE portal_seat_requests SET state = 'cancelled', decided_at = now() WHERE id = 'cancel';
SET LOCAL ROLE NONE;

DO $$
BEGIN
  ASSERT to_regclass('ext.portal_approval_requests') IS NULL;
  ASSERT NOT has_table_privilege('svc_scim', 'portal_workflow_notifications', 'SELECT');
  ASSERT NOT has_table_privilege('svc_backstage', 'portal_workflow_applications', 'SELECT');
  ASSERT (SELECT bool_and(recipient::uuid::text = recipient AND recipient <> recipient_login)
    FROM portal_workflow_notifications);
  ASSERT (SELECT array_agg(id || '/' || action || '/' || recipient_login ORDER BY id, action, recipient)
    FROM portal_workflow_notifications) = ARRAY[
      'aws/request/jisoo.han', 'fast/approve/minji.kim', 'quick/approve/maya.patel',
      'transfer/request/daniel.cho', 'vpn/request/bob', 'vpn-mobile/request/jisoo.han'];
  ASSERT (SELECT workflow_name FROM portal_workflow_notifications WHERE id = 'vpn') = '재택근무용 원격 접속';
  ASSERT (SELECT workflow_name FROM portal_workflow_notifications WHERE id = 'vpn-mobile') = '출장용 원격 접속';
  ASSERT NOT EXISTS (SELECT FROM portal_workflow_notifications WHERE id = 'aws' AND workflow_name IS NOT NULL);
  ASSERT (SELECT bool_and(workflow_name = '회사 AI 도우미') FROM portal_workflow_notifications WHERE id = 'fast');
  ASSERT (SELECT workflow_name FROM portal_workflow_notifications WHERE id = 'transfer') = '디자인 도구';
  ASSERT (SELECT bool_and(group_name = 'app:chatgpt:users') FROM portal_workflow_notifications WHERE id = 'fast');
END
$$;
INSERT INTO portal_notification_receipts (id, action, recipient) SELECT id, action, recipient FROM portal_workflow_notifications;

-- Reassign Figma while pending. The former approver already has a receipt.
SET LOCAL ROLE NONE;
DELETE FROM grouper_memberships_lw_v WHERE group_name = 'app:approvers:figmaSeats' AND subject_id = :'wf_daniel';
INSERT INTO grouper_memberships_lw_v VALUES ('app:approvers:figmaSeats','members','ad',:'wf_jisoo','figma-review');
DO $$
DECLARE former varchar(126) := (SELECT subject_id FROM portal_employees WHERE login = 'daniel.cho');
BEGIN
  -- The old approver's previously opened form no longer authorizes a decision.
  UPDATE portal_seat_requests SET state = 'approved', reviewer = former, decided_at = now()
    WHERE id = 'transfer' AND state = 'pending'
      AND id IN (SELECT id FROM portal_pending_seat_approvers WHERE approver = former);
  ASSERT NOT FOUND;
END
$$;
DO $$
BEGIN
  ASSERT (SELECT array_agg(recipient_login) FROM portal_workflow_notifications WHERE id = 'transfer')
    = ARRAY['jisoo.han'];
END
$$;
INSERT INTO portal_notification_receipts (id, action, recipient)
SELECT e.id, e.action, e.recipient FROM portal_workflow_notifications e
LEFT JOIN portal_notification_receipts r USING (id, action, recipient) WHERE r.id IS NULL;

UPDATE portal_seat_requests SET state = 'rejected', reviewer = :'wf_jisoo', decided_at = now() WHERE id = 'transfer';
UPDATE grouper_attribute_assign_value SET value_string = 'complete' WHERE attribute_assign_id = 'v-state';
-- Grouper can persist the state before the decision log arrives.
DO $$
BEGIN
  ASSERT NOT EXISTS (SELECT FROM portal_workflow_notifications WHERE id = 'vpn');
END
$$;
UPDATE grouper_attribute_assign_value SET value_string = format(
  '{"logEntries":[{"action":"initiate","subjectSourceId":"ad","subjectId":"%s"},
    {"action":"approve","subjectSourceId":"ad","subjectId":"%s"}]}', :'wf_minji', :'wf_bob')
  WHERE attribute_assign_id = 'v-log';
UPDATE grouper_attribute_assign_value SET value_string = 'rejected' WHERE attribute_assign_id = 'm-state';
UPDATE grouper_attribute_assign_value SET value_string = format(
  '{"logEntries":[{"action":"initiate","subjectSourceId":"ad","subjectId":"%s"},
    {"action":"disapprove","subjectSourceId":"ad","subjectId":"%s"}]}', :'wf_minji', :'wf_jisoo')
  WHERE attribute_assign_id = 'm-log';
-- Membership may be visible before the daemon has delivered mail and saved its last entry.
DO $$
BEGIN
  ASSERT (SELECT applying AND reason = '재택근무' FROM portal_workflow_applications WHERE id = 'vpn');
  ASSERT (SELECT action FROM portal_workflow_notifications WHERE id = 'vpn') = 'approve';
  ASSERT (SELECT NOT applying AND decision_reason = '출장 일정을 확인해 주세요.'
    FROM portal_workflow_applications WHERE id = 'vpn-mobile');
  -- Delayed mail for the already delivered 'quick' result must not generate a second notification.
  UPDATE grouper_attribute_assign_value SET value_string = jsonb_insert(value_string::jsonb,
    '{logEntries,-1}', '{"action":"addedSubjectToGroup"}', true)::text WHERE attribute_assign_id IN ('v-log','q-log');
  ASSERT (SELECT applying FROM portal_workflow_applications WHERE id = 'vpn');
  INSERT INTO grouper_attribute_assign_value VALUES ('v-mailed','complete'), ('q-mailed','complete');
  ASSERT (SELECT NOT applying FROM portal_workflow_applications WHERE id = 'vpn');
END
$$;
SET LOCAL ROLE NONE;
INSERT INTO grouper_memberships_lw_v VALUES ('app:approvers:figmaSeats','members','ad',:'wf_new','figma-review');
-- The two forms share reviewers. Only the pending AWS request follows the new reviewer.
UPDATE grouper_memberships_lw_v SET subject_id = :'wf_maya'
  WHERE group_id = 'aws-review' AND subject_id = :'wf_jisoo';
DO $$
BEGIN
  ASSERT (SELECT count(*) FROM portal_workflow_notifications) = 6;
  ASSERT (SELECT count(*) FROM portal_notification_receipts) = 7;
  ASSERT (SELECT array_agg(id || '/' || recipient_login ORDER BY id)
    FROM portal_workflow_notifications WHERE action = 'request') = ARRAY['aws/maya.patel'];
  ASSERT (SELECT array_agg(e.id || '/' || e.action || '/' || e.recipient_login ORDER BY e.id)
    FROM portal_pending_notifications e) = ARRAY['aws/request/maya.patel', 'transfer/disapprove/minji.kim',
      'vpn/approve/minji.kim', 'vpn-mobile/disapprove/minji.kim'];
  INSERT INTO relay.portal_notification_publications (id, action, recipient)
    SELECT id, action, recipient FROM portal_pending_notifications WHERE id = 'aws';
  ASSERT (SELECT count(*) FROM portal_pending_notifications) = 3;
  UPDATE relay.portal_notification_publications SET published_at = now() - interval '14 minutes 59 seconds'
    WHERE id = 'aws';
  ASSERT NOT EXISTS (SELECT FROM portal_pending_notifications WHERE id = 'aws');
  UPDATE relay.portal_notification_publications SET published_at = now() - interval '15 minutes' WHERE id = 'aws';
  ASSERT EXISTS (SELECT FROM portal_pending_notifications WHERE id = 'aws');
  INSERT INTO relay.portal_notification_publications (id, action, recipient, published_at)
    SELECT id, action, recipient, now() FROM portal_pending_notifications WHERE id = 'aws'
    ON CONFLICT (id, action, recipient) DO UPDATE SET published_at = excluded.published_at;
  ASSERT NOT EXISTS (SELECT FROM portal_pending_notifications WHERE id = 'aws');
  INSERT INTO relay.portal_notification_receipts (id, action, recipient)
    SELECT id, action, recipient FROM relay.portal_notification_publications WHERE id = 'aws';
  UPDATE relay.portal_notification_publications SET published_at = now() - interval '15 minutes' WHERE id = 'aws';
  ASSERT NOT EXISTS (SELECT FROM portal_pending_notifications WHERE id = 'aws');
  -- Historical receipts remain, but only results are eligible for delivery.
  ASSERT (SELECT count(*) FROM portal_notification_receipts WHERE id = 'transfer' AND action = 'request') = 2;
  ASSERT (SELECT array_agg(action || '/' || workflow_name ORDER BY id, action)
    FROM portal_workflow_notifications WHERE group_name = 'access:VPN') =
    ARRAY['approve/재택근무용 원격 접속', 'approve/재택근무용 원격 접속', 'disapprove/출장용 원격 접속'];
  ASSERT NOT EXISTS (SELECT FROM portal_workflow_notifications
    GROUP BY id, action, recipient HAVING count(*) > 1);
END
$$;

-- A reused or ambiguous login must never pick up a previous employee's decisions.
SET LOCAL ROLE NONE;
DO $$
DECLARE applicant_id varchar(126) := (SELECT subject_id FROM grouper_members WHERE id = 'wf-minji');
BEGIN
  UPDATE grouper_members SET subject_identifier2 = 'minji.park' WHERE id = 'wf-minji';
  ASSERT (SELECT count(*) FROM portal_workflow_notifications WHERE recipient = applicant_id
    AND recipient_login = 'minji.park') = 4;
  ASSERT EXISTS (SELECT FROM portal_notification_receipts WHERE id = 'fast' AND recipient = applicant_id);

  UPDATE grouper_members SET subject_identifier2 = NULL WHERE id = 'wf-minji';
  ASSERT NOT EXISTS (SELECT FROM portal_workflow_notifications WHERE recipient = applicant_id);
  UPDATE grouper_members SET subject_identifier2 = 'minji.kim' WHERE id = 'wf-minji';
  INSERT INTO grouper_members (id, subject_id, subject_identifier2) VALUES ('duplicate', applicant_id, 'other.login');
  ASSERT NOT EXISTS (SELECT FROM portal_workflow_notifications WHERE recipient = applicant_id);
  DELETE FROM grouper_members WHERE id = 'duplicate';
  UPDATE grouper_members SET subject_identifier2 = 'MINJI.KIM' WHERE id = 'wf-new';
  ASSERT NOT EXISTS (SELECT FROM portal_workflow_notifications WHERE recipient_login = 'minji.kim');
  DELETE FROM grouper_memberships_lw_v WHERE group_id = 'employee' AND subject_id = applicant_id;
  ASSERT NOT EXISTS (SELECT FROM portal_workflow_notifications WHERE recipient_login = 'minji.kim');
  ASSERT (SELECT count(*) FROM portal_workflow_notifications) = 2;
END
$$;
ROLLBACK;
\echo Verified notification visibility, GUID receipts, unique delivery addresses, reassignment and per-form names
