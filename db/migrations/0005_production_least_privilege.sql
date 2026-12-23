-- 0005 production least-privilege security hardening:
--   1. Revokes broad PUBLIC / anon / authenticated access on application tables, views, sequences, schema, and defaults.
--   2. Switches v_consumption_enriched from SECURITY DEFINER behavior to security_invoker = true.
--   3. Enables Row-Level Security (RLS) on all 18 application-owned tables (default-deny for API roles).
--   4. Provisions and grants strictly scoped least-privilege access & RLS policies for runtime role `plsd_app` (`NOBYPASSRLS`).
-- Note: Safe and idempotent across both Supabase PostgreSQL 17+ (`anon`/`authenticated`/`supabase_admin` present)
--       and local/CI PostgreSQL instances (`POSTGRES_USER: postgres` or non-superuser `plsd_owner`).

-- 1. Provision or harden dedicated non-bypassrls runtime role `plsd_app` when permitted by caller privileges.
--    Never stores passwords in migrations; operators enable LOGIN + vault password out-of-band on Supabase.
DO $$
DECLARE
  v_is_super        boolean;
  v_can_create_role boolean;
  v_is_test_db      boolean;
  v_app_super       boolean;
  v_app_createdb    boolean;
  v_app_createrole  boolean;
  v_app_bypassrls   boolean;
BEGIN
  SELECT rolsuper, (rolsuper OR rolcreaterole)
    INTO v_is_super, v_can_create_role
  FROM pg_catalog.pg_roles WHERE rolname = current_user;

  v_is_test_db := pg_catalog.current_database() ~* '(^|[_-])(test|ci|scratch)([_-]|$)';

  IF v_can_create_role THEN
    SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls
      INTO v_app_super, v_app_createdb, v_app_createrole, v_app_bypassrls
    FROM pg_catalog.pg_roles WHERE rolname = 'plsd_app';

    IF NOT FOUND THEN
      -- On production/Supabase/dev databases (or when Supabase API roles exist), ensure plsd_app exists with NOBYPASSRLS.
      IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname IN ('anon', 'authenticated', 'supabase_admin'))
         OR NOT v_is_test_db THEN
        CREATE ROLE plsd_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
      END IF;
    ELSE
      IF v_app_super THEN
        IF v_is_super THEN
          ALTER ROLE plsd_app NOSUPERUSER;
        ELSE
          RAISE EXCEPTION '0005: role plsd_app has SUPERUSER and cannot be hardened by %', current_user;
        END IF;
      END IF;
      IF v_app_createdb OR v_app_createrole OR v_app_bypassrls THEN
        BEGIN
          ALTER ROLE plsd_app NOCREATEDB NOCREATEROLE NOBYPASSRLS;
        EXCEPTION
          WHEN insufficient_privilege THEN
            RAISE EXCEPTION '0005: cannot harden pre-existing role plsd_app as % (missing ADMIN OPTION); recreate plsd_app as % or execute as superuser', current_user, current_user;
        END;
      END IF;
    END IF;
  END IF;
END $$;

-- 2. Schema-level lockdown & default-ACL cleanup for PUBLIC / anon / authenticated
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname IN ('anon', 'authenticated')) THEN
    REVOKE ALL ON SCHEMA public FROM PUBLIC, anon, authenticated;
    EXECUTE pg_catalog.format('GRANT USAGE ON SCHEMA public TO %I', current_user);
    IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'service_role') THEN
      GRANT USAGE ON SCHEMA public TO service_role;
    END IF;
    IF (EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'anon') AND pg_catalog.has_schema_privilege('anon', 'public', 'USAGE,CREATE'))
       OR (EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'authenticated') AND pg_catalog.has_schema_privilege('authenticated', 'public', 'USAGE,CREATE')) THEN
      RAISE EXCEPTION '0005: failed to revoke public schema access from anon/authenticated as % (caller must own schema public)', current_user;
    END IF;
  END IF;

  IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'anon') THEN
    EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM PUBLIC, anon';
    EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM PUBLIC, anon';
    EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM PUBLIC, anon';
  END IF;

  IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'authenticated') THEN
    EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM authenticated';
    EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM authenticated';
    EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM authenticated';
  END IF;
END $$;

-- 3. Enable RLS on all 18 application-owned tables BEFORE any REVOKE updates pg_class.relacl.
--    Acquiring AccessExclusiveLock in alphabetical order first prevents AB-BA deadlocks with
--    concurrent autovacuum (FORCE is intentionally omitted so owner/migration connection remains operational).
ALTER TABLE public.alerts            ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.allocations       ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.audit_log         ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.consumption       ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.depots            ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.forecasts         ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.inventory         ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.iot_events        ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.locations         ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.priority_scores   ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.routes            ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.schema_migrations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.simulation_runs   ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.supplies          ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.terrain           ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.users             ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.vehicles          ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.weather           ENABLE ROW LEVEL SECURITY;

-- 4. Revoke PUBLIC, anon, and authenticated privileges across all 18 application tables, view, sequences, and PostGIS extent RPC
DO $$
DECLARE
  v_tables text[] := ARRAY[
    'alerts','allocations','audit_log','consumption','depots','forecasts',
    'inventory','iot_events','locations','priority_scores','routes',
    'schema_migrations','simulation_runs','supplies','terrain','users',
    'vehicles','weather'
  ];
  v_seqs text[] := ARRAY[
    'alerts_id_seq','allocations_id_seq','audit_log_id_seq',
    'consumption_id_seq','forecasts_id_seq','iot_events_id_seq',
    'priority_scores_id_seq','simulation_runs_id_seq','users_id_seq'
  ];
  t text;
  s text;
  r text;
BEGIN
  FOREACH t IN ARRAY v_tables LOOP
    EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON TABLE public.%I FROM PUBLIC', t);
    FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
      IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = r) THEN
        EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON TABLE public.%I FROM %I', t, r);
      END IF;
    END LOOP;
  END LOOP;

  REVOKE ALL PRIVILEGES ON TABLE public.v_consumption_enriched FROM PUBLIC;
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = r) THEN
      EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON TABLE public.v_consumption_enriched FROM %I', r);
    END IF;
  END LOOP;

  FOREACH s IN ARRAY v_seqs LOOP
    EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON SEQUENCE public.%I FROM PUBLIC', s);
    FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
      IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = r) THEN
        EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON SEQUENCE public.%I FROM %I', s, r);
      END IF;
    END LOOP;
  END LOOP;
END $$;

-- Address all three SECURITY DEFINER public.st_estimatedextent overloads where ownership allows;
-- on hosted Supabase where supabase_admin owns PostGIS, insufficient_privilege is caught safely and
-- external RPC access must also be closed via Data API removal / PUBLIC schema lockdown.
DO $$
DECLARE
  sig text;
  sigs text[] := ARRAY[
    'public.st_estimatedextent(text, text)',
    'public.st_estimatedextent(text, text, text)',
    'public.st_estimatedextent(text, text, text, boolean)'
  ];
  r text;
BEGIN
  FOREACH sig IN ARRAY sigs LOOP
    BEGIN
      EXECUTE 'REVOKE EXECUTE ON FUNCTION ' || sig || ' FROM PUBLIC';
      FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
        IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = r) THEN
          EXECUTE 'REVOKE EXECUTE ON FUNCTION ' || sig || pg_catalog.format(' FROM %I', r);
        END IF;
      END LOOP;
    EXCEPTION
      WHEN undefined_function THEN NULL;
      WHEN insufficient_privilege THEN
        RAISE NOTICE '0005: cannot alter supabase_admin-owned function % as %; enforce Data API restriction', sig, current_user;
    END;
  END LOOP;
END $$;

-- 5. Fix SECURITY DEFINER view behavior
ALTER VIEW public.v_consumption_enriched SET (security_invoker = true);

-- 6. Apply narrowly scoped per-tier grants and explicit RLS policies for `plsd_app` (zero policies for anon/authenticated)
DO $$
DECLARE
  v_read_only_tables text[] := ARRAY[
    'schema_migrations','supplies','locations','depots','vehicles',
    'routes','terrain','weather','consumption'
  ];
  v_append_only_tables text[] := ARRAY['audit_log','simulation_runs'];
  v_cache_tables text[] := ARRAY['iot_events','forecasts','alerts','priority_scores','allocations'];
  v_all_tables text[] := ARRAY[
    'alerts','allocations','audit_log','consumption','depots','forecasts',
    'inventory','iot_events','locations','priority_scores','routes',
    'schema_migrations','simulation_runs','supplies','terrain','users',
    'vehicles','weather'
  ];
  v_seqs text[] := ARRAY[
    'alerts_id_seq','allocations_id_seq','audit_log_id_seq',
    'consumption_id_seq','forecasts_id_seq','iot_events_id_seq',
    'priority_scores_id_seq','simulation_runs_id_seq','users_id_seq'
  ];
  v_write_seqs text[] := ARRAY[
    'alerts_id_seq','allocations_id_seq','audit_log_id_seq',
    'forecasts_id_seq','iot_events_id_seq','priority_scores_id_seq',
    'simulation_runs_id_seq','users_id_seq'
  ];
  t text;
  s text;
BEGIN
  IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'plsd_app') THEN
    EXECUTE 'GRANT USAGE ON SCHEMA public TO plsd_app';
    EXECUTE 'REVOKE CREATE ON SCHEMA public FROM plsd_app';

    -- Clear any pre-existing broad grants before applying tight per-tier grants
    FOREACH t IN ARRAY v_all_tables LOOP
      EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON TABLE public.%I FROM plsd_app', t);
    END LOOP;
    EXECUTE 'REVOKE ALL PRIVILEGES ON TABLE public.v_consumption_enriched FROM plsd_app';
    FOREACH s IN ARRAY v_seqs LOOP
      EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON SEQUENCE public.%I FROM plsd_app', s);
    END LOOP;

    -- Tier 1 & 2: Read-only schema_migrations + reference/topology/history tables
    FOREACH t IN ARRAY v_read_only_tables LOOP
      EXECUTE pg_catalog.format('GRANT SELECT ON TABLE public.%I TO plsd_app', t);
      EXECUTE pg_catalog.format('DROP POLICY IF EXISTS plsd_app_select ON public.%I', t);
      EXECUTE pg_catalog.format('CREATE POLICY plsd_app_select ON public.%I FOR SELECT TO plsd_app USING (true)', t);
    END LOOP;

    -- Tier 3: Append-only audit_log & simulation_runs (no UPDATE or DELETE)
    FOREACH t IN ARRAY v_append_only_tables LOOP
      EXECUTE pg_catalog.format('GRANT SELECT, INSERT ON TABLE public.%I TO plsd_app', t);
      EXECUTE pg_catalog.format('DROP POLICY IF EXISTS plsd_app_select ON public.%I', t);
      EXECUTE pg_catalog.format('DROP POLICY IF EXISTS plsd_app_insert ON public.%I', t);
      EXECUTE pg_catalog.format('CREATE POLICY plsd_app_select ON public.%I FOR SELECT TO plsd_app USING (true)', t);
      EXECUTE pg_catalog.format('CREATE POLICY plsd_app_insert ON public.%I FOR INSERT TO plsd_app WITH CHECK (true)', t);
    END LOOP;

    -- Tier 4: Mutable users directory (no DELETE; deactivation uses is_active + token_version)
    GRANT SELECT, INSERT, UPDATE ON TABLE public.users TO plsd_app;
    DROP POLICY IF EXISTS plsd_app_select ON public.users;
    DROP POLICY IF EXISTS plsd_app_insert ON public.users;
    DROP POLICY IF EXISTS plsd_app_update ON public.users;
    CREATE POLICY plsd_app_select ON public.users FOR SELECT TO plsd_app USING (true);
    CREATE POLICY plsd_app_insert ON public.users FOR INSERT TO plsd_app WITH CHECK (true);
    CREATE POLICY plsd_app_update ON public.users FOR UPDATE TO plsd_app USING (true) WITH CHECK (true);

    -- Tier 5a: Live stock levels (`inventory`: SELECT and UPDATE only)
    GRANT SELECT, UPDATE ON TABLE public.inventory TO plsd_app;
    DROP POLICY IF EXISTS plsd_app_select ON public.inventory;
    DROP POLICY IF EXISTS plsd_app_update ON public.inventory;
    CREATE POLICY plsd_app_select ON public.inventory FOR SELECT TO plsd_app USING (true);
    CREATE POLICY plsd_app_update ON public.inventory FOR UPDATE TO plsd_app USING (true) WITH CHECK (true);

    -- Tier 5b: Telemetry event log & recomputable analytical cache tables (SELECT, INSERT, DELETE)
    FOREACH t IN ARRAY v_cache_tables LOOP
      EXECUTE pg_catalog.format('GRANT SELECT, INSERT, DELETE ON TABLE public.%I TO plsd_app', t);
      EXECUTE pg_catalog.format('DROP POLICY IF EXISTS plsd_app_select ON public.%I', t);
      EXECUTE pg_catalog.format('DROP POLICY IF EXISTS plsd_app_insert ON public.%I', t);
      EXECUTE pg_catalog.format('DROP POLICY IF EXISTS plsd_app_delete ON public.%I', t);
      EXECUTE pg_catalog.format('CREATE POLICY plsd_app_select ON public.%I FOR SELECT TO plsd_app USING (true)', t);
      EXECUTE pg_catalog.format('CREATE POLICY plsd_app_insert ON public.%I FOR INSERT TO plsd_app WITH CHECK (true)', t);
      EXECUTE pg_catalog.format('CREATE POLICY plsd_app_delete ON public.%I FOR DELETE TO plsd_app USING (true)', t);
    END LOOP;

    -- View and sequences matching writable tables only (consumption_id_seq omitted intentionally)
    GRANT SELECT ON TABLE public.v_consumption_enriched TO plsd_app;
    FOREACH s IN ARRAY v_write_seqs LOOP
      EXECUTE pg_catalog.format('GRANT USAGE, SELECT ON SEQUENCE public.%I TO plsd_app', s);
    END LOOP;
  END IF;
END $$;
