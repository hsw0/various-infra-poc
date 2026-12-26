\getenv password RELAY_DB_PASSWORD
SELECT format('CREATE ROLE svc_relay LOGIN PASSWORD %L', :'password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'svc_relay') \gexec

\connect grouper
BEGIN;
GRANT CONNECT ON DATABASE grouper TO svc_relay;
CREATE SCHEMA IF NOT EXISTS relay;
CREATE TABLE IF NOT EXISTS relay.slack_receipts (
  sequence_number bigint PRIMARY KEY
);
GRANT USAGE ON SCHEMA relay TO svc_relay;
GRANT SELECT, INSERT ON relay.slack_receipts TO svc_relay;
COMMIT;
