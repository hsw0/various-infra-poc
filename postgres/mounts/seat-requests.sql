\connect grouper
BEGIN;
SET LOCAL ROLE svc_grouper;

-- Applicant and reviewer are immutable AD subject IDs. Logins can be renamed or reused.
-- The desired state remains on the Grouper membership after approval.
CREATE TABLE IF NOT EXISTS ext.portal_seat_requests (
  id varchar(126) PRIMARY KEY DEFAULT gen_random_uuid()::text,
  service varchar(126) NOT NULL CHECK (btrim(service) <> ''),
  applicant varchar(126) NOT NULL,
  display_name varchar(256) NOT NULL,
  seat varchar(32) NOT NULL CHECK (btrim(seat) <> ''),
  cents integer NOT NULL,
  reason varchar(500) NOT NULL CHECK (btrim(reason) <> ''),
  previous jsonb NOT NULL,
  requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  state varchar(32) NOT NULL DEFAULT 'pending',
  reviewer varchar(126),
  decision_reason varchar(500) CHECK (decision_reason IS NULL OR (state = 'rejected' AND btrim(decision_reason) <> '')),
  decided_at timestamptz,
  CHECK (cents >= 0 AND (seat <> 'Return' OR cents = 0))
);
-- Replace the original unconditional self-review ban on existing demo volumes.
ALTER TABLE ext.portal_seat_requests
  DROP CONSTRAINT IF EXISTS portal_seat_requests_check2,
  DROP CONSTRAINT IF EXISTS portal_seat_decision,
  ADD CONSTRAINT portal_seat_decision CHECK ((state = 'pending' AND reviewer IS NULL AND decided_at IS NULL)
    OR (state = 'cancelled' AND reviewer IS NULL AND decided_at IS NOT NULL)
    OR (state IN ('approved','rejected') AND reviewer IS NOT NULL AND decided_at IS NOT NULL));
CREATE UNIQUE INDEX IF NOT EXISTS portal_one_open_seat_request
  ON ext.portal_seat_requests (service, applicant) WHERE state = 'pending';
CREATE INDEX IF NOT EXISTS portal_seat_history
  ON ext.portal_seat_requests (applicant, requested_at DESC);

-- The last login known to Grouper remains useful when reviewing former employees.
-- Look it up by subject ID only. A past and a current account can share a login.
CREATE OR REPLACE VIEW ext.portal_ad_subjects AS
SELECT subject_id, nullif(lower(subject_identifier2), '') AS login
FROM grouper.grouper_members WHERE subject_source = 'ad';

CREATE OR REPLACE VIEW ext.portal_employees AS
SELECT DISTINCT m.subject_id, a.login FROM grouper.grouper_memberships_lw_v m
JOIN ext.portal_ad_subjects a USING (subject_id)
WHERE m.group_name = 'access:org:Employee' AND m.list_name = 'members' AND m.subject_source = 'ad';

-- A membership with missing attributes must still count as an existing assignment.
CREATE OR REPLACE VIEW ext.portal_current_seats AS
SELECT c.target_id AS service, c.subject_id AS applicant,
  jsonb_build_object('membership', c.membership_id, 'seat', c.new_seat, 'cents', c.new_cents) AS previous,
  c.managed IS TRUE AND EXISTS (
    SELECT FROM license.return_capacity b WHERE b.target_id = c.target_id AND b.full
  ) AS return_batch_full
FROM license.comparison c
WHERE c.source_id = 'ad' AND c.membership_id IS NOT NULL;

-- Submission and approval use the same published choices. A former employee can
-- return an existing seat. A full batch delays approval without blocking submission.
CREATE OR REPLACE VIEW ext.portal_seat_choices AS
SELECT o.target_id AS service, e.subject_id AS applicant, o.seat, o.max_cents,
  coalesce(c.previous, '{}'::jsonb) AS previous, false AS return_batch_full
FROM license.seat_options o CROSS JOIN ext.portal_employees e
LEFT JOIN ext.portal_current_seats c ON c.service = o.target_id AND c.applicant = e.subject_id
UNION ALL
SELECT c.service, c.applicant, 'Return', 0, c.previous, c.return_batch_full
FROM ext.portal_current_seats c JOIN ext.portal_seat_products p USING (service);

-- Recheck after locking the service and the previous membership. Retired choices
-- and stale snapshots can still be rejected or cancelled without rewriting history.
CREATE OR REPLACE VIEW ext.portal_pending_seat_checks AS
SELECT r.id,
  coalesce(r.previous = c.previous AND r.cents BETWEEN 0 AND c.max_cents
    AND (r.seat, r.cents) IS DISTINCT FROM (c.previous->>'seat', (c.previous->>'cents')::bigint)
    AND NOT c.return_batch_full, false) AS approvable,
  coalesce(c.return_batch_full, false) AS return_batch_full
FROM ext.portal_seat_requests r
LEFT JOIN ext.portal_seat_choices c USING (service, applicant, seat)
WHERE r.state = 'pending';
COMMIT;
