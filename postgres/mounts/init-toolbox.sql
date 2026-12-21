-- The official image runs this once, while initializing an empty data directory.
\getenv password TOOLBOX_DB_PASSWORD
CREATE ROLE svc_toolbox LOGIN CREATEDB CREATEROLE PASSWORD :'password';
-- PostgreSQL 16+ requires SET membership to assign a database to a newly created owner.
ALTER ROLE svc_toolbox SET createrole_self_grant = 'inherit, set';
