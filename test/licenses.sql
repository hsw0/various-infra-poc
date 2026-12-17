-- Only run in the disposable cluster created by postgres-init.sh.
\connect grouper
CREATE TABLE grouper.grouper_groups (id varchar(126), name varchar(512), enabled varchar(1) DEFAULT 'T');
CREATE TABLE grouper.grouper_composites (owner varchar(126));
CREATE TABLE grouper.grouper_fields (id varchar(126), name varchar(126), type varchar(32));
CREATE TABLE grouper.grouper_members (id varchar(126), subject_id varchar(126), subject_source varchar(126) DEFAULT 'ad',
  subject_identifier2 varchar(126));
GRANT SELECT ON grouper.grouper_members TO svc_grouper;
CREATE TABLE grouper.grouper_memberships (id varchar(126), member_id varchar(126), owner_group_id varchar(126),
  field_id varchar(126) DEFAULT 'list', enabled varchar(1) DEFAULT 'T', mship_type varchar(32) DEFAULT 'immediate');
CREATE TABLE grouper.grouper_aval_asn_mship_v (membership_id varchar(126), attribute_def_name_name varchar(512),
  value_string varchar(4096), value_integer bigint, enabled varchar(1) DEFAULT 'T');
CREATE TABLE grouper.grouper_memberships_lw_v (
  group_name varchar(512), list_name varchar(126), subject_source varchar(126), subject_id varchar(126)
);
INSERT INTO grouper.grouper_groups VALUES ('c','app:chatgpt:users'), ('f','app:figma:users');
INSERT INTO grouper.grouper_groups VALUES ('v','app:video:users');
SET ROLE svc_grouper;
CREATE TABLE grouper.grouper_config (
  config_file_name varchar(256), config_key varchar(512), config_sequence integer,
  config_value varchar(4096), config_value_clob varchar(1048576)
);
INSERT INTO grouper.grouper_config VALUES
  ('grouper.properties','unrelated',0,'not a catalog',NULL),
  ('grouper.properties','portal.syscall.catalog',0,NULL,'{"products":[
    {"id":"figma","group":"app:figma:users","name":"디자인 도구","fulfillment":"manual","seats":{"Dev":{},"Collab":{},"View":{},"Full":{}}},
    {"id":"chatgpt","group":"app:chatgpt:users","name":"회사 AI 도우미","fulfillment":"groupBudget","seats":{"Enterprise":{}}},
    {"id":"video","group":"app:video:users","name":"화상 회의","fulfillment":"groupBudget","seats":{"Host":{}}}]}');
RESET ROLE;
INSERT INTO grouper.grouper_fields VALUES ('list','members','list');
INSERT INTO grouper.grouper_members SELECT n, n FROM generate_series(1,12) n;
INSERT INTO grouper.grouper_memberships_lw_v VALUES
  ('app:license:operators','members','ad','bob'), ('app:license:operators','members','other','alice');
\i :license_sql
\i :license_sql

-- Keep the shared fixture empty for workflow-notifications and seat-requests.
-- The Java ledger tests seed their own copy of this database.
BEGIN;
SET LOCAL plpgsql.check_asserts = on;
SET LOCAL search_path = license, pg_catalog;
INSERT INTO grouper.grouper_memberships VALUES ('f1','1','f'), ('c1','1','c');
INSERT INTO grouper.grouper_aval_asn_mship_v VALUES
  ('f1','app:license:seatType','View',NULL), ('f1','app:license:monthlyLimitCents',NULL,0),
  ('c1','app:license:seatType','Enterprise',NULL), ('c1','app:license:monthlyLimitCents',NULL,2147483647);
INSERT INTO observed_seats VALUES ('figma','f','ad','3','Enterprise',1000,true);

SET LOCAL ROLE svc_grouper;
DO $$
BEGIN
  ASSERT (SELECT action FROM comparison WHERE membership_id = 'c1') = 'ADD';
  ASSERT (SELECT action FROM comparison WHERE membership_id = 'f1') = 'ADD';
  ASSERT (SELECT action FROM comparison WHERE subject_id = '3') = 'REVIEW';
  ASSERT (SELECT max_cents FROM seat_options WHERE target_id = 'figma' AND seat = 'View') = 0;
  ASSERT (SELECT max_cents FROM seat_options WHERE target_id = 'video' AND seat = 'Host') >= 2000;
  ASSERT NOT EXISTS (SELECT FROM seat_options WHERE target_id = 'video' AND seat = 'Enterprise');
  ASSERT (SELECT string_agg(target_id || ':' || group_id, ',' ORDER BY target_id) FROM budget_targets)
    = 'chatgpt:c,video:v';
  ASSERT NOT EXISTS (SELECT FROM budget_seats WHERE group_id = 'f');
  ASSERT has_table_privilege('svc_grouper', 'license.budget_input', 'SELECT');
  ASSERT NOT EXISTS (SELECT FROM return_capacity rc WHERE rc.full);
  ASSERT NOT has_schema_privilege('svc_scim', 'license', 'USAGE');
  ASSERT NOT has_any_column_privilege('svc_grouper', 'license.target', 'UPDATE');
  ASSERT NOT has_any_column_privilege('svc_grouper', 'license.change_plan_item', 'UPDATE');
  ASSERT NOT has_table_privilege('svc_grouper', 'license.observed_seats', 'DELETE');
  ASSERT NOT has_table_privilege('svc_grouper', 'license.managed_seats', 'DELETE');
  ASSERT NOT has_table_privilege('svc_license', 'license.observed_seats', 'SELECT,DELETE');
  ASSERT NOT has_column_privilege('svc_license', 'license.change_plan_item', 'snapshot', 'UPDATE');
  ASSERT NOT has_column_privilege('svc_license', 'license.target', 'group_id', 'UPDATE');
END
$$;
RESET ROLE;

DO $$
DECLARE limits integer[] := ARRAY[1,1,1,1,2,2,3,3,4,4,5,5,5];
BEGIN
  -- An out-of-range budget or a seat from a different service needs review.
  UPDATE grouper.grouper_aval_asn_mship_v SET value_integer = 2147483648
    WHERE membership_id = 'c1' AND value_integer IS NOT NULL;
  ASSERT (SELECT action FROM comparison WHERE membership_id = 'c1') = 'REVIEW';
  UPDATE grouper.grouper_aval_asn_mship_v SET value_integer = 100
    WHERE membership_id = 'c1' AND value_integer IS NOT NULL;
  UPDATE grouper.grouper_aval_asn_mship_v SET value_string = 'Full'
    WHERE membership_id = 'c1' AND value_string IS NOT NULL;
  ASSERT (SELECT action FROM comparison WHERE membership_id = 'c1') = 'REVIEW';
  UPDATE grouper.grouper_aval_asn_mship_v SET value_integer = 1
    WHERE membership_id = 'f1' AND value_integer IS NOT NULL;
  ASSERT (SELECT action FROM comparison WHERE membership_id = 'f1') = 'REVIEW';
  UPDATE grouper.grouper_aval_asn_mship_v SET value_string = 'Full'
    WHERE membership_id = 'f1' AND value_string IS NOT NULL;
  UPDATE grouper.grouper_aval_asn_mship_v SET value_integer = -1
    WHERE membership_id = 'f1' AND value_integer IS NOT NULL;
  ASSERT (SELECT action FROM comparison WHERE membership_id = 'f1') = 'REVIEW';
  UPDATE grouper.grouper_aval_asn_mship_v SET value_integer = 0
    WHERE membership_id = 'f1' AND value_integer IS NOT NULL;
  ASSERT (SELECT action FROM comparison WHERE membership_id = 'f1') = 'ADD';
  -- A second value of the wrong type still counts as a duplicate.
  INSERT INTO grouper.grouper_aval_asn_mship_v VALUES ('f1','app:license:seatType',NULL,1);
  ASSERT (SELECT action FROM comparison WHERE membership_id = 'f1') = 'REVIEW';

  FOR n IN 0..12 LOOP
    IF n > 0 THEN
      INSERT INTO observed_seats VALUES ('video','v','ad',n::text,'Host',2000,true);
    END IF;
    ASSERT (SELECT allowance FROM removal_limits WHERE target_id = 'video' AND plan_id IS NULL) = limits[n+1];
  END LOOP;
END
$$;
ROLLBACK;
\echo Verified seat catalog, comparison, return limits and ledger privileges
