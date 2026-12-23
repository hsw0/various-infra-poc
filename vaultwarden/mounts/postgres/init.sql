\getenv password VAULTWARDEN_DB_PASSWORD
SELECT format('CREATE ROLE svc_vaultwarden LOGIN PASSWORD %L', :'password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'svc_vaultwarden') \gexec
SELECT 'CREATE DATABASE vaultwarden OWNER svc_vaultwarden TEMPLATE template0
  ENCODING ''UTF8'' LC_CTYPE ''C.UTF-8'' LC_COLLATE ''C'''
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'vaultwarden') \gexec
