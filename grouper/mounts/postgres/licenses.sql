\connect grouper
BEGIN;
SELECT 'CREATE ROLE license_owner NOLOGIN' WHERE NOT EXISTS
  (SELECT FROM pg_roles WHERE rolname = 'license_owner') \gexec
CREATE SCHEMA IF NOT EXISTS license AUTHORIZATION license_owner;
-- Read only published seat definitions. The ledger owner does not need access
-- to the other Grouper configuration files.
SET LOCAL ROLE svc_grouper;
CREATE OR REPLACE VIEW ext.portal_seat_products AS
SELECT product->>'id' AS service, product->>'group' AS group_name,
       product->>'name' AS title, product->'seats' AS seats, product->>'fulfillment' AS fulfillment
FROM (
  SELECT string_agg(coalesce(config_value_clob, config_value), '' ORDER BY config_sequence)::jsonb AS catalog
  FROM grouper.grouper_config
  WHERE config_file_name = 'grouper.properties' AND config_key = 'portal.syscall.catalog'
) published, jsonb_array_elements(catalog->'products') product
WHERE jsonb_typeof(product->'seats') = 'object';
RESET ROLE;
GRANT USAGE ON SCHEMA grouper, ext TO license_owner;
GRANT SELECT ON ext.portal_seat_products TO license_owner;
GRANT SELECT ON grouper.grouper_groups, grouper.grouper_fields, grouper.grouper_members,
  grouper.grouper_memberships, grouper.grouper_composites, grouper.grouper_aval_asn_mship_v,
  grouper.grouper_memberships_lw_v TO license_owner;
SET LOCAL ROLE license_owner;
SET LOCAL search_path = license, pg_catalog;

-- Pin the original UUID. Recreating a group with its old name must not transfer ownership.
CREATE TABLE IF NOT EXISTS target (
  target_id varchar(126) PRIMARY KEY CHECK (btrim(target_id) <> ''),
  group_id varchar(126) UNIQUE NOT NULL,
  allow_empty_until timestamptz,
  allow_empty_seat jsonb,
  UNIQUE (target_id, group_id)
);
INSERT INTO target (target_id, group_id)
SELECT p.service, g.id FROM ext.portal_seat_products p
JOIN grouper.grouper_groups g ON g.name = p.group_name
ON CONFLICT (target_id) DO NOTHING;

-- Group-based services record internal budgets. Figma models the manual seat ledger.
-- Only explicitly managed records can be changed. The subject key is the AD
-- consistency GUID. Keep mutable display attributes out of the comparison digest.
CREATE TABLE IF NOT EXISTS observed_seats (
  target_id varchar(126) NOT NULL,
  group_id varchar(126) NOT NULL,
  source_id varchar(126) NOT NULL DEFAULT 'ad' CHECK (source_id = 'ad'),
  subject_id varchar(126) NOT NULL CHECK (btrim(subject_id) <> ''),
  seat varchar(32), cents integer, managed boolean NOT NULL DEFAULT false,
  PRIMARY KEY (target_id, group_id, source_id, subject_id),
  FOREIGN KEY (target_id, group_id) REFERENCES target (target_id, group_id)
);

-- Aggregate the two attributes before joining membership IDs. This keeps the
-- Grouper attribute view out of the larger membership join and preserves missing values.
CREATE OR REPLACE VIEW desired_seats AS
WITH attributes AS (
  SELECT a.membership_id,
    CASE WHEN count(*) FILTER (WHERE a.attribute_def_name_name = 'app:license:seatType') = 1
      THEN max(a.value_string) FILTER (WHERE a.attribute_def_name_name = 'app:license:seatType') END AS seat,
    CASE WHEN count(*) FILTER (WHERE a.attribute_def_name_name = 'app:license:monthlyLimitCents') = 1
      THEN max(a.value_integer) FILTER (WHERE a.attribute_def_name_name = 'app:license:monthlyLimitCents') END AS cents
  FROM grouper.grouper_aval_asn_mship_v a
  WHERE a.enabled = 'T'
    AND a.attribute_def_name_name IN ('app:license:seatType', 'app:license:monthlyLimitCents')
  GROUP BY a.membership_id
)
SELECT t.target_id, t.group_id, u.subject_source AS source_id, u.subject_id, m.id AS membership_id, a.seat, a.cents
FROM target t
JOIN grouper.grouper_memberships m ON m.owner_group_id = t.group_id
JOIN grouper.grouper_fields f ON f.id = m.field_id AND f.name = 'members' AND f.type = 'list'
JOIN grouper.grouper_members u ON u.id = m.member_id
LEFT JOIN attributes a ON a.membership_id = m.id
WHERE m.enabled = 'T' AND m.mship_type = 'immediate' AND u.subject_source = 'ad';

-- Apply the published catalog to new requests and both sides of a comparison.
CREATE OR REPLACE VIEW seat_options AS
SELECT p.service AS target_id, s.seat,
  CASE WHEN p.fulfillment = 'manual' AND s.seat = 'View' THEN 0 ELSE 2147483647 END AS max_cents
FROM ext.portal_seat_products p CROSS JOIN LATERAL jsonb_object_keys(p.seats) s(seat);

-- Missing, malformed or unmanaged data must never become an automatic removal.
CREATE OR REPLACE VIEW comparison AS
SELECT target_id, group_id, source_id, subject_id, d.membership_id,
  o.seat AS old_seat, o.cents AS old_cents, o.managed, o.xmin::text AS revision,
  d.seat AS new_seat, d.cents AS new_cents,
  CASE
    WHEN d.subject_id IS NOT NULL AND NOT EXISTS (
      SELECT FROM seat_options s WHERE s.target_id = d.target_id AND s.seat = d.seat
        AND d.cents BETWEEN 0 AND s.max_cents) THEN 'REVIEW'
    WHEN o.subject_id IS NULL THEN 'ADD'
    WHEN NOT o.managed OR NOT EXISTS (
      SELECT FROM seat_options s WHERE s.target_id = o.target_id AND s.seat = o.seat
        AND o.cents BETWEEN 0 AND s.max_cents) THEN 'REVIEW'
    WHEN d.subject_id IS NULL THEN 'REMOVE'
    WHEN (d.seat, d.cents) IS DISTINCT FROM (o.seat, o.cents) THEN 'UPDATE'
  END AS action
FROM desired_seats d FULL JOIN observed_seats o USING (target_id, group_id, source_id, subject_id);

CREATE TABLE IF NOT EXISTS change_plan (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  target_id varchar(126) NOT NULL REFERENCES target,
  fulfillment varchar(32) NOT NULL CHECK (fulfillment IN ('manual', 'groupBudget')),
  recovery boolean NOT NULL DEFAULT false,
  captured_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  expires_at timestamptz NOT NULL DEFAULT clock_timestamp() + interval '12 hours',
  digest varchar(126), approved_by varchar(126), approved_at timestamptz
);
-- Regular plans retain the full comparison. A recovery captures only the return
-- reviewed by the operator and is committed with its verification.
CREATE TABLE IF NOT EXISTS change_plan_item (
  plan_id bigint NOT NULL REFERENCES change_plan,
  snapshot comparison NOT NULL,
  subject_id varchar(126) GENERATED ALWAYS AS ((snapshot).subject_id) STORED,
  ticket uuid, status varchar(32) NOT NULL, attempts integer NOT NULL DEFAULT 0,
  checked_at timestamptz, error varchar(126),
  PRIMARY KEY (plan_id, subject_id)
);
CREATE OR REPLACE VIEW worklist AS
SELECT i.plan_id, p.captured_at, p.expires_at, p.digest, p.approved_by, p.approved_at,
  (i.snapshot).*, i.ticket, i.status, i.attempts, i.checked_at, i.error, p.recovery
FROM change_plan_item i JOIN change_plan p ON p.id = i.plan_id
WHERE (i.snapshot).action IS NOT NULL;

-- A service must still point to its original, enabled direct-membership group.
-- The writer can check the scope and operator without reading unrelated Grouper records.
CREATE OR REPLACE VIEW seat_scope AS
SELECT t.target_id, t.group_id, p.fulfillment,
  EXISTS (SELECT FROM desired_seats d WHERE d.target_id = t.target_id) AS populated,
  EXISTS (SELECT FROM grouper.grouper_groups
    WHERE id = t.group_id AND name = p.group_name AND name = 'app:' || t.target_id || ':users' AND enabled = 'T')
  AND NOT EXISTS (SELECT FROM grouper.grouper_composites WHERE owner = t.group_id)
  AND EXISTS (SELECT FROM grouper.grouper_fields WHERE name = 'members' AND type = 'list')
  AND NOT EXISTS (
    SELECT FROM grouper.grouper_memberships m
    JOIN grouper.grouper_fields f ON f.id = m.field_id AND f.name = 'members' AND f.type = 'list'
    LEFT JOIN grouper.grouper_members u ON u.id = m.member_id
    WHERE m.owner_group_id = t.group_id AND m.enabled = 'T'
      AND (m.mship_type <> 'immediate' OR u.subject_source IS DISTINCT FROM 'ad'
        OR nullif(btrim(u.subject_id), '') IS NULL))
  AND NOT EXISTS (
    SELECT FROM observed_seats o WHERE o.target_id = t.target_id AND
      (SELECT count(*) FROM grouper.grouper_members u
       WHERE u.subject_source = o.source_id AND u.subject_id = o.subject_id) <> 1) AS valid
FROM target t JOIN ext.portal_seat_products p ON p.service = t.target_id
WHERE p.fulfillment IN ('manual', 'groupBudget');

-- Identify a budget by its group UUID as well as the employee. The same
-- employee may have unrelated budgets in several services.
CREATE OR REPLACE VIEW budget_targets AS
SELECT target_id, group_id FROM seat_scope WHERE fulfillment = 'groupBudget';

-- The SQL provisioner compares strings and ignores REVIEW on either side of a matched membership.
CREATE OR REPLACE VIEW budget_seats AS
SELECT group_id, subject_id, CASE WHEN action = 'REVIEW' THEN 'REVIEW' ELSE old_seat END AS seat,
  old_cents::text AS cents
FROM comparison JOIN budget_targets USING (target_id, group_id) WHERE revision IS NOT NULL;
CREATE OR REPLACE VIEW budget_input AS
SELECT i.plan_id, t.group_id, i.subject_id,
  CASE WHEN (i.snapshot).action = 'REVIEW' THEN 'REVIEW' ELSE (i.snapshot).new_seat END AS seat,
  (i.snapshot).new_cents::text AS cents
FROM change_plan_item i JOIN change_plan p ON p.id = i.plan_id
JOIN budget_targets t ON t.target_id = p.target_id AND t.group_id = (i.snapshot).group_id
WHERE p.fulfillment = 'groupBudget' AND NOT p.recovery;

CREATE OR REPLACE VIEW operators AS
SELECT subject_id FROM grouper.grouper_memberships_lw_v
WHERE group_name = 'app:license:operators' AND list_name = 'members' AND subject_source = 'ad';

-- Only this updatable view admits ledger writes. External rows remain visible in
-- comparison for review, but the writer cannot adopt, overwrite or remove one.
CREATE OR REPLACE VIEW managed_seats AS
SELECT o.*, o.xmin::text AS revision FROM observed_seats o WHERE o.managed
WITH LOCAL CHECK OPTION;

-- Bind a final return to exactly one managed row, including its revision. A
-- subsequent grant to the same person needs a separate acknowledgement.
CREATE OR REPLACE VIEW ledger_state AS
SELECT t.target_id, s.has_managed, s.final_seat,
  coalesce(s.final_seat = t.allow_empty_seat AND t.allow_empty_until > clock_timestamp(), false) AS confirmed
FROM target t CROSS JOIN LATERAL (
  SELECT count(*) > 0 AS has_managed,
    CASE WHEN count(*) = 1 THEN jsonb_agg(to_jsonb(m))->0 END AS final_seat
  FROM (SELECT * FROM managed_seats WHERE target_id = t.target_id LIMIT 2) m
) s;

-- The live queue and the captured plan use the same limit. A full queue blocks
-- the next managed return, but the plan may still apply up to the limit.
CREATE OR REPLACE VIEW removal_limits AS
SELECT target_id, plan_id, removals, managed, least(5, greatest(1, managed / 2)) AS allowance
FROM (
  SELECT t.target_id, NULL::bigint AS plan_id,
    count(*) FILTER (WHERE c.action = 'REMOVE') AS removals, count(*) FILTER (WHERE c.managed) AS managed
  FROM target t LEFT JOIN comparison c USING (target_id) GROUP BY t.target_id
  UNION ALL
  SELECT (snapshot).target_id, plan_id,
    count(*) FILTER (WHERE (snapshot).action = 'REMOVE'), count(*) FILTER (WHERE (snapshot).managed)
  FROM change_plan_item GROUP BY (snapshot).target_id, plan_id
) counts;

CREATE OR REPLACE VIEW return_capacity AS
SELECT target_id, removals >= allowance AS "full" FROM removal_limits WHERE plan_id IS NULL;

-- Immediate departures can exceed the normal limit. Show only valid, managed
-- removals and bind each recovery code to one employee, revision and fulfillment.
CREATE OR REPLACE VIEW excess_returns AS
SELECT c.target_id, c.subject_id, c.old_seat, c.old_cents, c.revision, s.fulfillment,
  'R-' || upper(left(encode(sha256(convert_to(jsonb_build_array(s.fulfillment, c)::text,
    'UTF8')), 'hex'), 12)) AS code
FROM comparison c JOIN seat_scope s USING (target_id, group_id)
JOIN removal_limits r ON r.target_id = c.target_id AND r.plan_id IS NULL
WHERE s.valid AND c.action = 'REMOVE' AND r.managed > 1 AND r.removals > r.allowance;

-- Keep the canonical snapshot serialization in PostgreSQL, including empty plans.
CREATE OR REPLACE VIEW plan_integrity AS
SELECT p.id, encode(sha256(convert_to(coalesce(
  (jsonb_agg(i.snapshot ORDER BY i.subject_id) FILTER (WHERE i.plan_id IS NOT NULL))::text,
  '[]'), 'UTF8')), 'hex') AS digest
FROM change_plan p LEFT JOIN change_plan_item i ON i.plan_id = p.id
GROUP BY p.id;

-- Check the desired membership before accepting a no-op. In particular, a
-- withdrawn ADD must be stale even when the observed seat is also absent.
CREATE OR REPLACE VIEW item_state AS
SELECT i.plan_id, i.subject_id, CASE
  WHEN (c.membership_id, c.new_seat, c.new_cents) IS DISTINCT FROM
    ((i.snapshot).membership_id, (i.snapshot).new_seat, (i.snapshot).new_cents) THEN 'STALE'
  WHEN c.action IS NULL THEN 'VERIFIED'
  WHEN c IS DISTINCT FROM i.snapshot THEN 'STALE'
  ELSE 'PENDING' END AS outcome
FROM change_plan_item i LEFT JOIN comparison c
  ON c.target_id = (i.snapshot).target_id AND c.subject_id = i.subject_id;

GRANT USAGE ON SCHEMA license TO svc_grouper, svc_license;
GRANT SELECT ON change_plan, worklist, comparison, excess_returns, budget_targets, budget_seats, budget_input,
  seat_options, return_capacity TO svc_grouper;

-- SeatLedger uses its own connection. Group IDs and captured items are immutable
-- to the writer, and the Grouper application role keeps read-only ledger access.
GRANT SELECT ON target, seat_scope, operators, managed_seats, ledger_state, removal_limits, excess_returns,
  comparison, change_plan, change_plan_item, plan_integrity, item_state TO svc_license;
GRANT UPDATE (allow_empty_until, allow_empty_seat) ON target TO svc_license;
GRANT INSERT (target_id, fulfillment, recovery), UPDATE (digest, approved_by, approved_at, expires_at) ON change_plan TO svc_license;
GRANT INSERT (plan_id, snapshot, ticket, status), UPDATE (status, attempts, checked_at, error)
  ON change_plan_item TO svc_license;
GRANT INSERT, UPDATE (seat, cents), DELETE ON managed_seats TO svc_license;
COMMIT;
