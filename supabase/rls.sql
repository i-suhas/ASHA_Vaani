-- ASHA Vaani on Supabase Postgres: deny-all Row Level Security for the browser-facing roles.
-- The app NEVER lets the browser query tables directly: every read/write goes through the FastAPI server,
-- which connects with the database owner (or service role) and enforces village scope itself.
-- Supabase exposes tables to `anon` and `authenticated` through PostgREST, so we enable RLS with no
-- policies (= no rows visible, no writes) and also revoke the default grants. Safe to run repeatedly.
-- Run AFTER `alembic upgrade head`:  psql "$DATABASE_URL" -f supabase/rls.sql
DO $$
DECLARE t record;
BEGIN
  FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename NOT IN ('spatial_ref_sys') LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t.tablename);
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
      EXECUTE format('REVOKE ALL ON public.%I FROM anon', t.tablename);
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
      EXECUTE format('REVOKE ALL ON public.%I FROM authenticated', t.tablename);
    END IF;
  END LOOP;
END $$;
-- RLS is not FORCEd: the table owner (the API's role) keeps full access, every other role sees nothing.
