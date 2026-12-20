\connect grouper
BEGIN;
SET LOCAL ROLE svc_grouper;
-- Match a return by AD consistency GUID, Grouper member UUID and provider ID.
-- The login at the time of suspension is only a label for operators.
CREATE TABLE IF NOT EXISTS ext.portal_paused_accounts (
  subject_id varchar(126) NOT NULL,
  login varchar(126) NOT NULL,
  service varchar(126) NOT NULL,
  member_id varchar(126) NOT NULL,
  user_id varchar(126) NOT NULL,
  paused_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (subject_id, service),
  UNIQUE (service, member_id),
  UNIQUE (service, user_id)
);
SELECT EXISTS (SELECT FROM ext.portal_paused_accounts);
COMMIT;
