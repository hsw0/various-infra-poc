-- Run after test/workflow-notifications.sql in the disposable cluster.
\set ON_ERROR_STOP on
\connect grouper
BEGIN;
SET LOCAL plpgsql.check_asserts = on;
SET LOCAL search_path = pg_catalog, ext, grouper;

DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_class WHERE oid = 'grouper.grouper_aval_asn_mship_v'::regclass AND relkind = 'r')
    OR NOT EXISTS (SELECT FROM grouper_groups WHERE id = 'f' AND name = 'app:figma:users')
  THEN RAISE EXCEPTION 'Expected the disposable Grouper tables from test/licenses.sql'; END IF;

  -- Backstage reads notifications. Only Grouper operates on requests and seat snapshots.
  ASSERT NOT EXISTS (SELECT FROM pg_class WHERE relnamespace = 'grouper'::regnamespace AND relname LIKE 'portal_%');
  ASSERT NOT has_table_privilege('svc_backstage', 'ext.portal_seat_requests', 'SELECT,INSERT,UPDATE,DELETE');
  ASSERT NOT has_table_privilege('svc_backstage', 'ext.portal_seat_choices', 'SELECT');
  ASSERT NOT has_table_privilege('svc_scim', 'ext.portal_current_seats', 'SELECT');
  ASSERT has_table_privilege('svc_grouper', 'ext.portal_seat_choices', 'SELECT');
END
$$;
-- Grouper owns this table in the real registry. Allow FOR UPDATE on the fixture.
GRANT SELECT (id), UPDATE (id) ON grouper_memberships TO svc_grouper;
INSERT INTO grouper_members (id, subject_id) VALUES
  ('seat-user', 'hana.lee'), ('seat-jisoo', 'jisoo.han'), ('seat-daniel', 'daniel.cho'),
  ('seat-former', 'former');
INSERT INTO grouper_memberships_lw_v VALUES
  ('access:org:Employee','members','ad','hana.lee','employee'),
  ('access:org:Employee','members','ad','jisoo.han','employee'),
  ('access:org:Employee','members','ad','daniel.cho','employee'),
  ('access:org:Employee','members','other','former','employee'),
  ('access:org:Employee','admins','ad','former','employee'),
  ('app:approvers:chatgptSeats','members','ad','jisoo.han','chatgpt-review'),
  ('app:approvers:figmaSeats','members','ad','daniel.cho','figma-review'),
  ('app:approvers:figmaSeats','members','ad','former','figma-review'),
  ('app:approvers:figmaSeats','members','ad','hana.lee','figma-review'),
  ('app:approvers:figmaSeats','members','other','alice','figma-review'),
  ('app:approvers:figmaSeats','admins','ad','bob','figma-review');

SET LOCAL ROLE svc_grouper;
-- A session-local prepared statement mirrors the portal's single INSERT ... SELECT.
PREPARE submit(varchar, varchar, varchar, integer, jsonb) AS
  INSERT INTO portal_seat_requests (service, applicant, display_name, seat, cents, reason, previous)
  SELECT service, applicant, '이하나', seat, $4, '결제 화면 개발', previous FROM portal_seat_choices
  WHERE service = $1 AND applicant = $2 AND seat = $3 AND $4 BETWEEN 0 AND max_cents
    AND previous - 'membership' = $5
    AND (previous->>'seat', (previous->>'cents')::bigint) IS DISTINCT FROM (seat, $4)
  ON CONFLICT DO NOTHING;

-- A rename changes the displayed login, never the holder of a pending seat.
SAVEPOINT rename_employee;
SET LOCAL ROLE NONE;
INSERT INTO grouper_members (id, subject_id, subject_identifier2) VALUES
  ('seat-original', '7ddaaf58-ec0c-4cce-9551-afafb4c401c0', 'Hana.Kim');
INSERT INTO grouper_memberships_lw_v VALUES
  ('access:org:Employee','members','ad','7ddaaf58-ec0c-4cce-9551-afafb4c401c0','employee');
SET LOCAL ROLE svc_grouper;
EXECUTE submit('video', 'hana.kim', 'Host', 2000, '{}');
EXECUTE submit('video', '7ddaaf58-ec0c-4cce-9551-afafb4c401c0', 'Host', 2000, '{}');
SET LOCAL ROLE NONE;
UPDATE grouper_members SET subject_identifier2 = 'Hana.Park' WHERE id = 'seat-original';
INSERT INTO grouper_members (id, subject_id, subject_identifier2) VALUES
  ('seat-new', '6100f95b-1cd3-44e0-983f-a148cbb9d419', 'Hana.Kim');
INSERT INTO grouper_memberships_lw_v VALUES
  ('access:org:Employee','members','ad','6100f95b-1cd3-44e0-983f-a148cbb9d419','employee');
SET LOCAL ROLE svc_grouper;
DO $$
BEGIN
  ASSERT (SELECT count(*) FROM portal_seat_requests) = 1;
  ASSERT (SELECT applicant = '7ddaaf58-ec0c-4cce-9551-afafb4c401c0' AND e.login = 'hana.park'
    FROM portal_seat_requests r JOIN portal_employees e ON e.subject_id = r.applicant);
  ASSERT (SELECT approvable FROM portal_pending_seat_checks);
  ASSERT NOT EXISTS (SELECT FROM portal_seat_choices WHERE applicant = 'hana.kim');
END
$$;
ROLLBACK TO rename_employee;
RELEASE SAVEPOINT rename_employee;
EXECUTE submit('figma', 'former', 'Dev', 1500, '{}');
EXECUTE submit('figma', 'hana.lee', 'Return', 0, '{}');
EXECUTE submit('figma', 'hana.lee', 'Dev', 1500, '{"seat":"Full","cents":2500}');
EXECUTE submit('unknown', 'hana.lee', 'Return', 0, '{}');
EXECUTE submit('chatgpt', 'hana.lee', 'Dev', 1500, '{}');
EXECUTE submit('figma', 'hana.lee', 'Enterprise', 6000, '{}');
EXECUTE submit('figma', 'hana.lee', 'View', 1, '{}');
DO $$
DECLARE bad record;
BEGIN
  ASSERT NOT EXISTS (SELECT FROM portal_current_seats);
  ASSERT NOT EXISTS (SELECT FROM portal_seat_requests);
  FOR bad IN SELECT * FROM (VALUES
    ('figma', 'Return', 1, 'Return must be free'),
    ('chatgpt', 'Enterprise', -1, 'Negative amount'),
    ('chatgpt', 'Enterprise', 2147483648, 'Overflow'),
    ('figma', 'Collab', 500, '   '),
    ('figma', 'Full', 2000, repeat('x', 501))
  ) AS invalid(service, seat, cents, reason) LOOP
    BEGIN
      INSERT INTO portal_seat_requests (service, applicant, display_name, seat, cents, reason, previous)
        VALUES (bad.service, 'hana.lee', '이하나', bad.seat, bad.cents, bad.reason, '{}');
      RAISE EXCEPTION 'Invalid request accepted for % / % / %', bad.service, bad.seat, bad.cents;
    EXCEPTION WHEN check_violation OR numeric_value_out_of_range OR string_data_right_truncation THEN NULL;
    END;
  END LOOP;
END
$$;
EXECUTE submit('video', 'hana.lee', 'Host', 2000, '{}');
EXECUTE submit('figma', 'hana.lee', 'Dev', 1500, '{}');
DO $$
DECLARE request_id text;
BEGIN
  DELETE FROM portal_seat_requests WHERE service = 'video';
  ASSERT FOUND;

  -- Each service has its own pending request. The portal uses ON CONFLICT to detect duplicate clicks.
  INSERT INTO portal_seat_requests (service, applicant, display_name, seat, cents, reason, previous)
    VALUES ('chatgpt', 'hana.lee', '이하나', 'Enterprise', 2147483647, repeat('x', 500), '{}');
  SELECT id INTO STRICT request_id FROM portal_seat_requests WHERE service = 'figma' AND applicant = 'hana.lee';
  ASSERT request_id IS NOT NULL;
  INSERT INTO portal_seat_requests (service, applicant, display_name, seat, cents, reason, previous)
    VALUES ('figma', 'hana.lee', '이하나', 'Full', 2000, '디자인 수정', '{}') ON CONFLICT DO NOTHING;
  ASSERT NOT FOUND;
  ASSERT (SELECT count(*) FROM portal_seat_requests WHERE applicant = 'hana.lee' AND state = 'pending') = 2;
  ASSERT (SELECT array_agg(service || '/' || approver ORDER BY service)
    FROM portal_pending_seat_approvers) = ARRAY['chatgpt/jisoo.han', 'figma/daniel.cho'];
  -- The same predicate guards both decisions and the inbox. Bob only handles assignments,
  -- and the ChatGPT approver may not decide on Figma requests.
  UPDATE portal_seat_requests SET state = 'approved', reviewer = 'bob', decided_at = clock_timestamp()
    WHERE id = request_id AND state = 'pending'
      AND id IN (SELECT id FROM portal_pending_seat_approvers WHERE approver = 'bob');
  ASSERT NOT FOUND;
  UPDATE portal_seat_requests SET state = 'rejected', reviewer = 'jisoo.han', decided_at = clock_timestamp()
    WHERE id = request_id AND state = 'pending'
      AND id IN (SELECT id FROM portal_pending_seat_approvers WHERE approver = 'jisoo.han');
  ASSERT NOT FOUND;

  UPDATE portal_seat_requests SET state = 'approved', reviewer = applicant, decided_at = clock_timestamp()
    WHERE id = request_id AND state = 'pending'
      AND id IN (SELECT id FROM portal_pending_seat_approvers WHERE approver = 'hana.lee');
  ASSERT NOT FOUND, 'A joint reviewer cannot approve their own request';
  BEGIN
    UPDATE portal_seat_requests SET state = 'rejected', reviewer = 'daniel.cho' WHERE id = request_id;
    RAISE EXCEPTION 'Decision accepted without a timestamp';
  EXCEPTION WHEN check_violation THEN NULL; END;
  BEGIN
    UPDATE portal_seat_requests SET state = 'rejected', reviewer = 'daniel.cho', decided_at = now(),
      decision_reason = repeat('x', 501) WHERE id = request_id;
    RAISE EXCEPTION 'Rejected with an overlong reason';
  EXCEPTION WHEN string_data_right_truncation THEN NULL; END;
  BEGIN
    UPDATE portal_seat_requests SET decision_reason = '반려 전 의견' WHERE id = request_id;
    RAISE EXCEPTION 'Pending request contains a decision reason';
  EXCEPTION WHEN check_violation THEN NULL; END;

  UPDATE portal_seat_requests SET state = 'cancelled', decided_at = clock_timestamp()
    WHERE service = 'chatgpt' AND applicant = 'hana.lee' AND state = 'pending';
  ASSERT FOUND;
  UPDATE portal_seat_requests SET state = 'approved', reviewer = 'daniel.cho', decided_at = clock_timestamp()
    WHERE id = request_id AND state = 'pending' AND id IN (SELECT id FROM portal_pending_seat_checks WHERE approvable)
      AND id IN (SELECT id FROM portal_pending_seat_approvers WHERE approver = 'daniel.cho');
  ASSERT FOUND;
  ASSERT NOT EXISTS (SELECT FROM portal_pending_seat_approvers);
END
$$;

-- Changing the Figma reviewer affects only pending requests.
SAVEPOINT rotate_reviewers;
EXECUTE submit('figma', 'hana.lee', 'Full', 2000, '{}');
SET LOCAL ROLE NONE;
UPDATE grouper_memberships_lw_v SET subject_id = 'jisoo.han'
  WHERE group_name = 'app:approvers:figmaSeats' AND subject_id = 'daniel.cho';
SET LOCAL ROLE svc_grouper;
DO $$
BEGIN
  ASSERT (SELECT p.approver = 'jisoo.han' FROM portal_pending_seat_approvers p
    JOIN portal_seat_requests r USING (id) WHERE r.applicant = 'hana.lee');
  ASSERT (SELECT reviewer = 'daniel.cho' FROM portal_seat_requests WHERE state = 'approved');
  ASSERT (SELECT reviewer IS NULL FROM portal_seat_requests WHERE state = 'cancelled');
END
$$;
ROLLBACK TO rotate_reviewers;
RELEASE SAVEPOINT rotate_reviewers;

-- Removing the other reviewer lets the applicant decide their own request.
SAVEPOINT sole_reviewer;
EXECUTE submit('figma', 'hana.lee', 'Full', 2000, '{}');
SET LOCAL ROLE NONE;
DELETE FROM grouper_memberships_lw_v WHERE group_id = 'figma-review' AND subject_id = 'daniel.cho';
SET LOCAL ROLE svc_grouper;
DO $$
BEGIN
  ASSERT (SELECT array_agg(approver::text) FROM portal_pending_seat_approvers) = ARRAY['hana.lee'];
  ASSERT EXISTS (SELECT FROM portal_pending_seat_notifications WHERE recipient = 'hana.lee');
  UPDATE portal_seat_requests SET state = 'approved', reviewer = applicant, decided_at = now()
    WHERE state = 'pending' AND id IN (SELECT id FROM portal_pending_seat_approvers WHERE approver = 'hana.lee');
  ASSERT FOUND;
END $$;
ROLLBACK TO sole_reviewer;
RELEASE SAVEPOINT sole_reviewer;

-- Stand in for Grouper's membership API. The application role never writes these fixture tables directly.
SET LOCAL ROLE NONE;
INSERT INTO grouper_memberships VALUES ('seat-f', 'seat-user', 'f');
INSERT INTO grouper_aval_asn_mship_v VALUES
  ('seat-f', 'app:license:seatType', 'Dev', NULL),
  ('seat-f', 'app:license:monthlyLimitCents', NULL, 1500);

SET LOCAL ROLE svc_grouper;
-- A different tab may have assigned, changed or increased the budget while the form was open.
EXECUTE submit('figma', 'hana.lee', 'Full', 2000, '{}');
EXECUTE submit('figma', 'hana.lee', 'Full', 2000, '{"seat":"Collab","cents":1500}');
EXECUTE submit('figma', 'hana.lee', 'Full', 2000, '{"seat":"Dev","cents":1400}');
EXECUTE submit('figma', 'hana.lee', 'Return', 0, '{"seat":"Dev","cents":1400}');
EXECUTE submit('figma', 'hana.lee', 'Dev', 1500, '{"seat":"Dev","cents":1500}');
DO $$
BEGIN
  ASSERT (SELECT previous FROM portal_current_seats WHERE service = 'figma' AND applicant = 'hana.lee')
    = '{"membership":"seat-f", "seat":"Dev", "cents":1500}'::jsonb;
  ASSERT NOT EXISTS (SELECT FROM portal_seat_requests WHERE state = 'pending');
END
$$;
EXECUTE submit('figma', 'hana.lee', 'Full', 2000, '{"seat":"Dev","cents":1500}');
DO $$
BEGIN
  ASSERT (SELECT approvable FROM portal_pending_seat_checks);
  UPDATE portal_seat_requests SET previous = previous || '{"membership":"replaced"}' WHERE state = 'pending';
  ASSERT NOT (SELECT approvable FROM portal_pending_seat_checks);
  UPDATE portal_seat_requests SET previous = previous || '{"membership":"seat-f"}' WHERE state = 'pending';
END
$$;

SET LOCAL ROLE NONE;
DELETE FROM grouper_memberships_lw_v WHERE group_name = 'access:org:Employee' AND subject_id = 'hana.lee';
SET LOCAL ROLE svc_grouper;
DO $$
BEGIN
  ASSERT NOT (SELECT approvable FROM portal_pending_seat_checks),
    'Approving a change after the applicant left must fail even with an unchanged budget';
END
$$;
SET LOCAL ROLE NONE;
INSERT INTO grouper_memberships_lw_v VALUES ('access:org:Employee','members','ad','hana.lee','employee');
UPDATE grouper_aval_asn_mship_v SET value_integer = 1800
  WHERE membership_id = 'seat-f' AND attribute_def_name_name = 'app:license:monthlyLimitCents';
SET LOCAL ROLE svc_grouper;
DO $$
BEGIN
  -- The decision predicate in portal-licenses.gsh must see a changed snapshot, even for a budget-only edit.
  UPDATE portal_seat_requests SET state = 'approved', reviewer = 'daniel.cho', decided_at = clock_timestamp()
    WHERE applicant = 'hana.lee' AND service = 'figma' AND state = 'pending'
      AND id IN (SELECT id FROM portal_pending_seat_checks WHERE approvable)
      AND id IN (SELECT id FROM portal_pending_seat_approvers WHERE approver = 'daniel.cho');
  ASSERT NOT FOUND;
END
$$;
SET LOCAL ROLE NONE;
DELETE FROM grouper_memberships_lw_v WHERE group_name = 'access:org:Employee' AND subject_id = 'hana.lee';
SET LOCAL ROLE svc_grouper;
DO $$
DECLARE request_id text;
BEGIN
  -- Leaving the company blocks upgrades, but an approver can reject pending requests and process returns.
  UPDATE portal_seat_requests SET state = 'rejected', reviewer = 'daniel.cho', decided_at = clock_timestamp(),
    decision_reason = '소속 변경으로 신청 자격이 없습니다.'
    WHERE applicant = 'hana.lee' AND service = 'figma' AND state = 'pending'
      AND id IN (SELECT id FROM portal_pending_seat_approvers WHERE approver = 'daniel.cho')
    RETURNING id INTO request_id;
  ASSERT (SELECT decision_reason FROM portal_seat_requests WHERE id = request_id) = '소속 변경으로 신청 자격이 없습니다.';
END
$$;
EXECUTE submit('figma', 'hana.lee', 'Full', 2000, '{"seat":"Dev","cents":1800}');
EXECUTE submit('figma', 'hana.lee', 'Return', 0, '{"seat":"Dev","cents":1800}');
DO $$
DECLARE request_id text;
BEGIN
  ASSERT (SELECT seat = 'Return' FROM portal_seat_requests WHERE state = 'pending');
  SELECT id INTO STRICT request_id FROM portal_seat_requests
    WHERE applicant = 'hana.lee' AND service = 'figma' AND state = 'pending';
  UPDATE portal_seat_requests SET state = 'approved', reviewer = 'daniel.cho', decided_at = clock_timestamp()
    WHERE id = request_id AND state = 'pending' AND id IN (SELECT id FROM portal_pending_seat_checks WHERE approvable)
      AND id IN (SELECT id FROM portal_pending_seat_approvers WHERE approver = 'daniel.cho');
  ASSERT FOUND;
  ASSERT (SELECT previous->>'cents' FROM portal_seat_requests WHERE id = request_id) = '1800';
END
$$;

SET LOCAL ROLE NONE;
DELETE FROM grouper_memberships WHERE id = 'seat-f';
SET LOCAL ROLE svc_grouper;
DO $$
BEGIN
  ASSERT NOT EXISTS (SELECT FROM portal_current_seats WHERE service = 'figma' AND applicant = 'hana.lee');
  ASSERT NOT EXISTS (SELECT FROM portal_seat_requests WHERE applicant = 'hana.lee' AND state = 'pending');
  ASSERT (SELECT count(*) FROM portal_seat_requests WHERE applicant = 'hana.lee' AND reviewer = 'daniel.cho'
    AND state = 'approved' AND decided_at IS NOT NULL) = 2;
END
$$;

-- Minji returned before the next ChatGPT budget sync. Approving Hana's return as
-- well would leave an empty group with two managed rows and no valid final return.
SET LOCAL ROLE NONE;
INSERT INTO grouper_members (id, subject_id) VALUES ('seat-other', 'minji.kim');
INSERT INTO grouper_memberships VALUES ('seat-c', 'seat-user', 'c');
INSERT INTO grouper_aval_asn_mship_v VALUES
  ('seat-c', 'app:license:seatType', 'Enterprise', NULL),
  ('seat-c', 'app:license:monthlyLimitCents', NULL, 3000);
INSERT INTO license.observed_seats VALUES
  ('chatgpt','c','ad','hana.lee','Enterprise',3000,true),
  ('chatgpt','c','ad','minji.kim','Enterprise',4500,true);
INSERT INTO grouper_memberships VALUES ('new-c', '1', 'c');
SET LOCAL ROLE svc_grouper;
EXECUTE submit('chatgpt', 'hana.lee', 'Return', 0, '{"seat":"Enterprise","cents":3000}');
DEALLOCATE submit;
DO $$
DECLARE request_id text;
BEGIN
  SELECT id INTO STRICT request_id FROM portal_pending_seat_checks;
  ASSERT (SELECT return_batch_full FROM portal_pending_seat_checks WHERE id = request_id);
  ASSERT NOT (SELECT return_batch_full FROM portal_current_seats WHERE service = 'chatgpt' AND applicant = '1');
  UPDATE portal_seat_requests SET state = 'approved', reviewer = 'jisoo.han', decided_at = clock_timestamp()
    WHERE id = request_id AND state = 'pending' AND id IN (SELECT id FROM portal_pending_seat_checks WHERE approvable)
      AND id IN (SELECT id FROM portal_pending_seat_approvers WHERE approver = 'jisoo.han');
  ASSERT NOT FOUND;
  ASSERT EXISTS (SELECT FROM portal_pending_seat_approvers WHERE id = request_id AND approver = 'jisoo.han');

END
$$;
-- Simulate a successful ledger run. test/seat-ledger.groovy exercises the real writer.
SET LOCAL ROLE NONE;
DELETE FROM license.observed_seats WHERE target_id = 'chatgpt' AND subject_id = 'minji.kim';
SET LOCAL ROLE svc_grouper;
DO $$
DECLARE request_id text;
BEGIN
  SELECT id INTO STRICT request_id FROM portal_pending_seat_checks;
  ASSERT NOT (SELECT return_batch_full FROM portal_pending_seat_checks WHERE id = request_id);
  UPDATE portal_seat_requests SET state = 'approved', reviewer = 'jisoo.han', decided_at = clock_timestamp()
    WHERE id = request_id AND state = 'pending' AND id IN (SELECT id FROM portal_pending_seat_checks WHERE approvable)
      AND id IN (SELECT id FROM portal_pending_seat_approvers WHERE approver = 'jisoo.han');
  ASSERT FOUND;
END
$$;
ROLLBACK;
\echo Verified seat approvers, validation, cancellation, stale budgets, Figma returns and consecutive ChatGPT returns
