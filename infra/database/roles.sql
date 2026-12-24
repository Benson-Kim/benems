-- The two database roles. Run once per database, connected to it as the administrator, before the first
-- migration. It sets no passwords: set them afterwards with \password, so none is ever in a file.
--
--   benems_migrator  owns every table. Used only by the migration task.
--   benems_runtime   used by the web server, workers and scheduled tasks. It owns nothing, so it can
--                    neither turn off row security or a trigger nor empty a table.

-- An administrator that is not a superuser needs this to act for the roles it creates.
SET createrole_self_grant = 'set, inherit';

CREATE ROLE benems_migrator LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION CONNECTION LIMIT 5;
CREATE ROLE benems_runtime LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION CONNECTION LIMIT 60;

-- Fixed for every connection, however it is opened: a table or function of the same name in another schema can
-- never be used by mistake, and a forgotten session cannot hold locks. A connection may ask for other limits, and
-- the server does: 15 seconds a statement, unless the address it is given names a limit.
ALTER ROLE benems_migrator SET search_path = public;
ALTER ROLE benems_migrator SET statement_timeout = '15min';
ALTER ROLE benems_migrator SET lock_timeout = '5s';
ALTER ROLE benems_migrator SET idle_in_transaction_session_timeout = '1min';
ALTER ROLE benems_runtime SET search_path = public;
ALTER ROLE benems_runtime SET statement_timeout = '15s';
ALTER ROLE benems_runtime SET lock_timeout = '5s';
ALTER ROLE benems_runtime SET idle_in_transaction_session_timeout = '10s';

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO benems_migrator;
GRANT USAGE ON SCHEMA public TO benems_runtime;

DO $$
BEGIN
    EXECUTE format('REVOKE ALL ON DATABASE %I FROM PUBLIC', current_database());
    EXECUTE format('GRANT CONNECT, CREATE ON DATABASE %I TO benems_migrator', current_database());
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO benems_runtime', current_database());
END;
$$;

-- Covers every table the migrations create later. TRUNCATE is left out on purpose.
ALTER DEFAULT PRIVILEGES FOR ROLE benems_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO benems_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE benems_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO benems_runtime;

-- Row security calls some functions as the runtime role. Nobody else needs any. The first command names no
-- schema because the right it removes is a default for the whole database, which a schema cannot take back.
ALTER DEFAULT PRIVILEGES FOR ROLE benems_migrator
    REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
ALTER DEFAULT PRIVILEGES FOR ROLE benems_migrator IN SCHEMA public
    GRANT EXECUTE ON FUNCTIONS TO benems_runtime;
