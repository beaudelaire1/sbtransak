-- Rôles PostgreSQL distincts (ARCHITECTURE.md §7.1) : à exécuter UNE fois par environnement,
-- en super-utilisateur, connecté à la base de l'application :
--     psql -U postgres -d sbtransak -v ON_ERROR_STOP=1 -f roles.sql
-- puis définir les mots de passe sans les écrire dans un fichier ni dans l'historique :
--     \password sbt_owner
--     \password sbt_app
--     \password sbt_readonly      (seulement le jour où un accès en lecture est nécessaire)
--
--   sbt_owner     propriétaire du schéma : migrations et createcachetable (service « migrate »)
--   sbt_app       application : lecture et écriture, sans DDL (services web, worker, scheduler).
--                 N'étant pas propriétaire des tables, il ne peut ni désactiver les déclencheurs
--                 d'immutabilité ni modifier le schéma.
--   sbt_readonly  lecture seule (support, reporting)
--
-- Le script est idempotent : il peut être relancé sans effet de bord.

\set ON_ERROR_STOP on

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'sbt_owner') THEN
        CREATE ROLE sbt_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'sbt_app') THEN
        CREATE ROLE sbt_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'sbt_readonly') THEN
        CREATE ROLE sbt_readonly LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
END
$$;

-- La base et le schéma appartiennent au propriétaire ; personne d'autre ne crée d'objets.
SELECT format('ALTER DATABASE %I OWNER TO sbt_owner', current_database()) \gexec
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', current_database()) \gexec
SELECT format('GRANT CONNECT, TEMPORARY ON DATABASE %I TO sbt_app', current_database()) \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO sbt_readonly', current_database()) \gexec
ALTER SCHEMA public OWNER TO sbt_owner;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO sbt_app, sbt_readonly;

-- Objets déjà présents (cas d'une base migrée avant la séparation des rôles).
DO $$
DECLARE r record;
BEGIN
    FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tableowner <> 'sbt_owner' LOOP
        EXECUTE format('ALTER TABLE public.%I OWNER TO sbt_owner', r.tablename);
    END LOOP;
    FOR r IN SELECT sequencename FROM pg_sequences WHERE schemaname = 'public' AND sequenceowner <> 'sbt_owner' LOOP
        EXECUTE format('ALTER SEQUENCE public.%I OWNER TO sbt_owner', r.sequencename);
    END LOOP;
    FOR r IN SELECT p.oid::regprocedure AS fn FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
             LEFT JOIN pg_depend d ON d.objid = p.oid AND d.deptype = 'e'
             WHERE n.nspname = 'public' AND d.objid IS NULL AND pg_get_userbyid(p.proowner) <> 'sbt_owner' LOOP
        EXECUTE format('ALTER FUNCTION %s OWNER TO sbt_owner', r.fn);
    END LOOP;
END
$$;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO sbt_app;
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO sbt_app;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO sbt_readonly;

-- Objets créés plus tard par les migrations (exécutées par sbt_owner).
ALTER DEFAULT PRIVILEGES FOR ROLE sbt_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO sbt_app;
ALTER DEFAULT PRIVILEGES FOR ROLE sbt_owner IN SCHEMA public
    GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO sbt_app;
ALTER DEFAULT PRIVILEGES FOR ROLE sbt_owner IN SCHEMA public
    GRANT SELECT ON TABLES TO sbt_readonly;

-- Garde-fous de session du rôle de lecture.
ALTER ROLE sbt_readonly SET default_transaction_read_only = on;
ALTER ROLE sbt_readonly SET statement_timeout = '30s';
