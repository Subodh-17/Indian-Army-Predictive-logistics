-- 0006 Supabase public-schema RLS & role hardening (idempotent; preserves 0005 intact).
--   1. Provisions dedicated non-bypassrls ingestion/worker role `plsd_worker` alongside `plsd_app`.
--   2. Creates non-exposed helper schema `app_internal` with SECURITY INVOKER context helpers (`SET search_path = pg_catalog`).
--   3. Revokes `PUBLIC`, `anon`, and `authenticated` privileges across schema `public`, all 18 app tables,
--      `v_consumption_enriched`, all 9 sequences, default ACLs, `spatial_ref_sys`, `geometry_columns`, `geography_columns`,
--      and `st_estimatedextent` (using guarded ownership blocks where hosted Supabase uses `supabase_admin`).
--   4. Enables RLS on `spatial_ref_sys` (when caller owns the table) and replaces blanket `0005` `USING (true)` /
--      `WITH CHECK (true)` policies on application tables with deny-by-default actor/role-scoped policies.

-- --------------------------------------------------------------------------- 1. Hardened roles (`plsd_app` & `plsd_worker`)
DO $$
DECLARE
  v_is_super        boolean;
  v_can_create_role boolean;
  v_is_test_db      boolean;
  v_role            text;
  v_super           boolean;
  v_createdb        boolean;
  v_createrole      boolean;
  v_bypassrls       boolean;
BEGIN
  SELECT rolsuper, (rolsuper OR rolcreaterole)
    INTO v_is_super, v_can_create_role
  FROM pg_catalog.pg_roles WHERE rolname = current_user;

  v_is_test_db := pg_catalog.current_database() ~* '(^|[_-])(test|ci|scratch)([_-]|$)';

  IF v_can_create_role THEN
    FOREACH v_role IN ARRAY ARRAY['plsd_app', 'plsd_worker'] LOOP
      SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls
        INTO v_super, v_createdb, v_createrole, v_bypassrls
      FROM pg_catalog.pg_roles WHERE rolname = v_role;

      IF NOT FOUND THEN
        IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname IN ('anon', 'authenticated', 'supabase_admin'))
           OR NOT v_is_test_db THEN
          EXECUTE pg_catalog.format(
            'CREATE ROLE %I NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS',
            v_role
          );
        END IF;
      ELSE
        IF v_super THEN
          IF v_is_super THEN
            EXECUTE pg_catalog.format('ALTER ROLE %I NOSUPERUSER', v_role);
          ELSE
            RAISE EXCEPTION '0006: role % has SUPERUSER and cannot be hardened by %', v_role, current_user;
          END IF;
        END IF;
        IF v_createdb OR v_createrole OR v_bypassrls THEN
          BEGIN
            EXECUTE pg_catalog.format('ALTER ROLE %I NOCREATEDB NOCREATEROLE NOBYPASSRLS', v_role);
          EXCEPTION
            WHEN insufficient_privilege THEN
              RAISE EXCEPTION '0006: cannot harden role % as % (missing ADMIN OPTION)', v_role, current_user;
          END;
        END IF;
      END IF;
    END LOOP;
  END IF;
END $$;

-- ------------------------------------------------------- 2. Non-exposed `app_internal` schema & STABLE INVOKER context helpers
CREATE SCHEMA IF NOT EXISTS app_internal;
REVOKE ALL ON SCHEMA app_internal FROM PUBLIC;

CREATE OR REPLACE FUNCTION app_internal.actor_role()
RETURNS text
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = pg_catalog
AS $$
  SELECT NULLIF(pg_catalog.current_setting('app.actor_role', true), ''::text);
$$;

CREATE OR REPLACE FUNCTION app_internal.actor_id()
RETURNS integer
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = pg_catalog
AS $$
  SELECT CASE
    WHEN pg_catalog.current_setting('app.actor_id', true) ~ '^[0-9]{1,9}$'
      THEN pg_catalog.current_setting('app.actor_id', true)::integer
    ELSE NULL::integer
  END;
$$;

CREATE OR REPLACE FUNCTION app_internal.auth_username()
RETURNS text
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = pg_catalog
AS $$
  SELECT NULLIF(pg_catalog.current_setting('app.auth_username', true), ''::text);
$$;

REVOKE ALL ON FUNCTION app_internal.actor_role() FROM PUBLIC;
REVOKE ALL ON FUNCTION app_internal.actor_id() FROM PUBLIC;
REVOKE ALL ON FUNCTION app_internal.auth_username() FROM PUBLIC;

DO $$
DECLARE
  v_r text;
BEGIN
  FOREACH v_r IN ARRAY ARRAY['anon', 'authenticated', 'authenticator'] LOOP
    IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = v_r) THEN
      EXECUTE pg_catalog.format('REVOKE ALL ON SCHEMA app_internal FROM %I', v_r);
      EXECUTE pg_catalog.format('REVOKE ALL ON FUNCTION app_internal.actor_role() FROM %I', v_r);
      EXECUTE pg_catalog.format('REVOKE ALL ON FUNCTION app_internal.actor_id() FROM %I', v_r);
      EXECUTE pg_catalog.format('REVOKE ALL ON FUNCTION app_internal.auth_username() FROM %I', v_r);
    END IF;
  END LOOP;

  FOREACH v_r IN ARRAY ARRAY['plsd_app', 'plsd_worker'] LOOP
    IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = v_r) THEN
      EXECUTE pg_catalog.format('GRANT USAGE ON SCHEMA app_internal TO %I', v_r);
      EXECUTE pg_catalog.format('GRANT EXECUTE ON FUNCTION app_internal.actor_role() TO %I', v_r);
      EXECUTE pg_catalog.format('GRANT EXECUTE ON FUNCTION app_internal.actor_id() TO %I', v_r);
      EXECUTE pg_catalog.format('GRANT EXECUTE ON FUNCTION app_internal.auth_username() TO %I', v_r);
    END IF;
  END LOOP;
END $$;

-- ------------------------------------------------ 3. Complete `PUBLIC` / `anon` / `authenticated` lockdown (incl. PostGIS)
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

DO $$
DECLARE
  v_r text;
BEGIN
  IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname IN ('anon', 'authenticated')) THEN
    REVOKE ALL ON SCHEMA public FROM PUBLIC, anon, authenticated;
    EXECUTE pg_catalog.format('GRANT USAGE ON SCHEMA public TO %I', current_user);
    IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'service_role') THEN
      GRANT USAGE ON SCHEMA public TO service_role;
    END IF;
  END IF;

  FOREACH v_r IN ARRAY ARRAY['PUBLIC', 'anon', 'authenticated'] LOOP
    IF v_r = 'PUBLIC' OR EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = v_r) THEN
      EXECUTE pg_catalog.format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM %s', v_r);
      EXECUTE pg_catalog.format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM %s', v_r);
      EXECUTE pg_catalog.format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM %s', v_r);
    END IF;
  END LOOP;
END $$;

-- Harden `v_consumption_enriched` (SECURITY INVOKER) and ensure all 18 app tables + sequences deny PUBLIC/anon/authenticated
ALTER VIEW public.v_consumption_enriched SET (security_invoker = true);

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
  v_t text;
  v_s text;
  v_r text;
BEGIN
  FOREACH v_t IN ARRAY v_tables LOOP
    EXECUTE pg_catalog.format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', v_t);
    EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON TABLE public.%I FROM PUBLIC', v_t);
    FOREACH v_r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
      IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = v_r) THEN
        EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON TABLE public.%I FROM %I', v_t, v_r);
      END IF;
    END LOOP;
  END LOOP;

  REVOKE ALL PRIVILEGES ON TABLE public.v_consumption_enriched FROM PUBLIC;
  FOREACH v_r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = v_r) THEN
      EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON TABLE public.v_consumption_enriched FROM %I', v_r);
    END IF;
  END LOOP;

  FOREACH v_s IN ARRAY v_seqs LOOP
    EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON SEQUENCE public.%I FROM PUBLIC', v_s);
    FOREACH v_r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
      IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = v_r) THEN
        EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON SEQUENCE public.%I FROM %I', v_s, v_r);
      END IF;
    END LOOP;
  END LOOP;
END $$;

-- Protect PostGIS metadata tables/views & SECURITY DEFINER `st_estimatedextent` where ownership permits.
-- On hosted Supabase (`supabase_admin`-owned PostGIS), catch `insufficient_privilege` and emit remediation NOTICE.
DO $$
DECLARE
  v_obj   text;
  v_sig   text;
  v_r     text;
  v_roles          text[] := '{}';
  v_owned          boolean;
  v_spatial_rls_ok boolean := false;
BEGIN
  -- Acquire AccessExclusiveLock on spatial_ref_sys via ENABLE ROW LEVEL SECURITY BEFORE
  -- any REVOKE updates pg_class.relacl. Otherwise a concurrent autovacuum holding
  -- ShareUpdateExclusiveLock on spatial_ref_sys can deadlock waiting on our pg_class
  -- tuple lock while we wait on its relation lock.
  IF pg_catalog.to_regclass('public.spatial_ref_sys') IS NOT NULL THEN
    SELECT coalesce(array_agg(rolname), '{}') INTO v_roles
    FROM pg_catalog.pg_roles WHERE rolname IN ('plsd_app', 'plsd_worker');

    SELECT (r.rolsuper OR pg_catalog.pg_has_role(current_user, c.relowner, 'MEMBER'))
      INTO v_owned
    FROM pg_catalog.pg_class c
    JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
    JOIN pg_catalog.pg_roles r ON r.rolname = current_user
    WHERE n.nspname = 'public' AND c.relname = 'spatial_ref_sys';

    IF coalesce(v_owned, false) THEN
      BEGIN
        ALTER TABLE public.spatial_ref_sys ENABLE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS plsd_spatial_select ON public.spatial_ref_sys;
        v_spatial_rls_ok := true;
      EXCEPTION
        WHEN insufficient_privilege THEN
          RAISE NOTICE '0006: cannot enable RLS on extension-owned public.spatial_ref_sys as %; remove `public` from PostgREST Exposed Schemas or run spatial_ref_sys hardening as extension owner', current_user;
      END;
    ELSE
      RAISE NOTICE '0006: skipping RLS on extension-owned public.spatial_ref_sys (not owned by %); remove `public` from PostgREST Exposed Schemas or run spatial_ref_sys hardening as extension owner', current_user;
    END IF;
  END IF;

  FOREACH v_obj IN ARRAY ARRAY['spatial_ref_sys', 'geometry_columns', 'geography_columns'] LOOP
    IF pg_catalog.to_regclass(pg_catalog.format('public.%I', v_obj)) IS NOT NULL THEN
      SELECT (r.rolsuper OR pg_catalog.pg_has_role(current_user, c.relowner, 'MEMBER'))
        INTO v_owned
      FROM pg_catalog.pg_class c
      JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
      JOIN pg_catalog.pg_roles r ON r.rolname = current_user
      WHERE n.nspname = 'public' AND c.relname = v_obj;

      IF coalesce(v_owned, false) THEN
        BEGIN
          EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON TABLE public.%I FROM PUBLIC', v_obj);
          FOREACH v_r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
            IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = v_r) THEN
              EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON TABLE public.%I FROM %I', v_obj, v_r);
            END IF;
          END LOOP;
        EXCEPTION
          WHEN insufficient_privilege THEN
            RAISE NOTICE '0006: cannot revoke Data API privileges on extension-owned public.% as %; remove `public` from PostgREST Exposed Schemas in Supabase API settings', v_obj, current_user;
        END;
      ELSE
        RAISE NOTICE '0006: skipping privilege revoke on extension-owned public.% (not owned by %); remove `public` from PostgREST Exposed Schemas or run as extension owner', v_obj, current_user;
      END IF;
    END IF;
  END LOOP;

  IF v_spatial_rls_ok AND array_length(v_roles, 1) IS NOT NULL THEN
    BEGIN
      FOREACH v_r IN ARRAY v_roles LOOP
        EXECUTE pg_catalog.format('GRANT SELECT ON TABLE public.spatial_ref_sys TO %I', v_r);
      END LOOP;
      EXECUTE 'CREATE POLICY plsd_spatial_select ON public.spatial_ref_sys FOR SELECT TO '
        || (SELECT string_agg(quote_ident(r), ', ') FROM unnest(v_roles) AS r)
        || ' USING ((SELECT app_internal.actor_role()) IN (''evaluator'', ''viewer'', ''operator'', ''admin'', ''system'', ''token_verify'', ''auth_lookup''))';
    EXCEPTION
      WHEN insufficient_privilege THEN
        RAISE NOTICE '0006: cannot enable RLS on extension-owned public.spatial_ref_sys as %; remove `public` from PostgREST Exposed Schemas or run spatial_ref_sys hardening as extension owner', current_user;
    END;
  END IF;

  FOREACH v_sig IN ARRAY ARRAY[
    'public.st_estimatedextent(text, text)',
    'public.st_estimatedextent(text, text, text)',
    'public.st_estimatedextent(text, text, text, boolean)'
  ] LOOP
    IF pg_catalog.to_regprocedure(v_sig) IS NOT NULL THEN
      SELECT (r.rolsuper OR pg_catalog.pg_has_role(current_user, p.proowner, 'MEMBER'))
        INTO v_owned
      FROM pg_catalog.pg_proc p
      JOIN pg_catalog.pg_roles r ON r.rolname = current_user
      WHERE p.oid = pg_catalog.to_regprocedure(v_sig);

      IF coalesce(v_owned, false) THEN
        BEGIN
          EXECUTE 'REVOKE EXECUTE ON FUNCTION ' || v_sig || ' FROM PUBLIC';
          FOREACH v_r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
            IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = v_r) THEN
              EXECUTE 'REVOKE EXECUTE ON FUNCTION ' || v_sig || pg_catalog.format(' FROM %I', v_r);
            END IF;
          END LOOP;
        EXCEPTION
          WHEN undefined_function THEN NULL;
          WHEN insufficient_privilege THEN
            RAISE NOTICE '0006: cannot revoke EXECUTE on extension-owned % as %; remove `public` from PostgREST Exposed Schemas', v_sig, current_user;
        END;
      ELSE
        RAISE NOTICE '0006: skipping EXECUTE revoke on extension-owned % (not owned by %); remove `public` from PostgREST Exposed Schemas', v_sig, current_user;
      END IF;
    END IF;
  END LOOP;
END $$;

-- ------------------------------------------- 4. Replace `0005` USING (true) policies with strict actor/role-scoped RLS
DO $$
DECLARE
  v_all_tables text[] := ARRAY[
    'alerts','allocations','audit_log','consumption','depots','forecasts',
    'inventory','iot_events','locations','priority_scores','routes',
    'schema_migrations','simulation_runs','supplies','terrain','users',
    'vehicles','weather'
  ];
  v_ref_tables text[] := ARRAY[
    'supplies','locations','depots','vehicles','routes','terrain','weather','consumption'
  ];
  v_baseline_tables text[] := ARRAY['alerts','priority_scores','allocations'];
  v_all_seqs text[] := ARRAY[
    'alerts_id_seq','allocations_id_seq','audit_log_id_seq',
    'consumption_id_seq','forecasts_id_seq','iot_events_id_seq',
    'priority_scores_id_seq','simulation_runs_id_seq','users_id_seq'
  ];
  v_app_write_seqs text[] := ARRAY[
    'alerts_id_seq','allocations_id_seq','audit_log_id_seq',
    'forecasts_id_seq','iot_events_id_seq','priority_scores_id_seq',
    'simulation_runs_id_seq','users_id_seq'
  ];
  v_worker_write_seqs text[] := ARRAY[
    'alerts_id_seq','allocations_id_seq','audit_log_id_seq',
    'forecasts_id_seq','iot_events_id_seq','priority_scores_id_seq'
  ];
  v_t text;
  v_s text;
  v_pol text;
  v_r text;
BEGIN
  -- Clear any 0005 or prior custom policies across all 18 app tables
  FOREACH v_t IN ARRAY v_all_tables LOOP
    FOR v_pol IN
      SELECT policyname FROM pg_catalog.pg_policies
      WHERE schemaname = 'public' AND tablename = v_t
        AND (policyname LIKE 'plsd\_%' ESCAPE '\')
    LOOP
      EXECUTE pg_catalog.format('DROP POLICY IF EXISTS %I ON public.%I', v_pol, v_t);
    END LOOP;
  END LOOP;

  -- Drop any existing helper privileges for runtime roles before rebuilding cleanly
  FOREACH v_r IN ARRAY ARRAY['plsd_app', 'plsd_worker'] LOOP
    IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = v_r) THEN
      EXECUTE pg_catalog.format('GRANT USAGE ON SCHEMA public TO %I', v_r);
      EXECUTE pg_catalog.format('REVOKE CREATE ON SCHEMA public FROM %I', v_r);
      FOREACH v_t IN ARRAY v_all_tables LOOP
        EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON TABLE public.%I FROM %I', v_t, v_r);
      END LOOP;
      EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON TABLE public.v_consumption_enriched FROM %I', v_r);
      EXECUTE pg_catalog.format('GRANT SELECT ON TABLE public.v_consumption_enriched TO %I', v_r);
      FOREACH v_s IN ARRAY v_all_seqs LOOP
        EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON SEQUENCE public.%I FROM %I', v_s, v_r);
      END LOOP;
    END IF;
  END LOOP;

  -- === `plsd_app` grants & policies ===
  IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'plsd_app') THEN
    -- schema_migrations: SELECT only for verified authenticated users or startup/CLI system context
    GRANT SELECT ON TABLE public.schema_migrations TO plsd_app;
    CREATE POLICY plsd_app_select ON public.schema_migrations
      FOR SELECT TO plsd_app
      USING ((SELECT app_internal.actor_role()) IN ('viewer', 'operator', 'admin', 'system'));

    -- Reference / topology / weather / historical consumption: SELECT only (never writable at runtime)
    FOREACH v_t IN ARRAY v_ref_tables LOOP
      EXECUTE pg_catalog.format('GRANT SELECT ON TABLE public.%I TO plsd_app', v_t);
      EXECUTE pg_catalog.format(
        'CREATE POLICY plsd_app_select ON public.%I FOR SELECT TO plsd_app '
        'USING ((SELECT app_internal.actor_role()) IN (''evaluator'', ''viewer'', ''operator'', ''admin'', ''system''))',
        v_t
      );
    END LOOP;

    -- users: strict identity & anti-escalation isolation (no enumeration, no cross-user writes, no DELETE)
    GRANT SELECT, INSERT, UPDATE ON TABLE public.users TO plsd_app;
    CREATE POLICY plsd_app_select ON public.users
      FOR SELECT TO plsd_app
      USING (
        (SELECT app_internal.actor_role()) IN ('admin', 'system')
        OR (
          (SELECT app_internal.actor_role()) IN ('viewer', 'operator', 'token_verify')
          AND id = (SELECT app_internal.actor_id())
        )
        OR (
          (SELECT app_internal.actor_role()) = 'auth_lookup'
          AND username = (SELECT app_internal.auth_username())
        )
      );
    CREATE POLICY plsd_app_insert ON public.users
      FOR INSERT TO plsd_app
      WITH CHECK (
        (SELECT app_internal.actor_role()) IN ('admin', 'system')
        AND role IN ('viewer', 'operator', 'admin')
      );
    CREATE POLICY plsd_app_update ON public.users
      FOR UPDATE TO plsd_app
      USING (
        (SELECT app_internal.actor_role()) IN ('admin', 'system')
        OR (
          (SELECT app_internal.actor_role()) IN ('viewer', 'operator')
          AND id = (SELECT app_internal.actor_id())
        )
      )
      WITH CHECK (
        (
          (SELECT app_internal.actor_role()) IN ('admin', 'system')
          AND role IN ('viewer', 'operator', 'admin')
        )
        OR (
          (SELECT app_internal.actor_role()) IN ('viewer', 'operator')
          AND id = (SELECT app_internal.actor_id())
          AND role = (SELECT app_internal.actor_role())
          AND is_active IS TRUE
        )
      );

    -- audit_log: admin-only read; authenticated/auth/system append-only (zero UPDATE/DELETE)
    GRANT SELECT, INSERT ON TABLE public.audit_log TO plsd_app;
    CREATE POLICY plsd_app_select ON public.audit_log
      FOR SELECT TO plsd_app
      USING ((SELECT app_internal.actor_role()) IN ('admin', 'system'));
    CREATE POLICY plsd_app_insert ON public.audit_log
      FOR INSERT TO plsd_app
      WITH CHECK (
        (SELECT app_internal.actor_role()) IN ('admin', 'operator', 'viewer', 'auth_lookup', 'system')
        AND outcome IN ('success', 'denied', 'failure')
      );

    -- inventory: read across evaluator/signed-in; update strictly operator/admin/system
    GRANT SELECT, UPDATE ON TABLE public.inventory TO plsd_app;
    CREATE POLICY plsd_app_select ON public.inventory
      FOR SELECT TO plsd_app
      USING ((SELECT app_internal.actor_role()) IN ('evaluator', 'viewer', 'operator', 'admin', 'system'));
    CREATE POLICY plsd_app_update ON public.inventory
      FOR UPDATE TO plsd_app
      USING ((SELECT app_internal.actor_role()) IN ('operator', 'admin', 'system'))
      WITH CHECK (
        (SELECT app_internal.actor_role()) IN ('operator', 'admin', 'system')
        AND stock >= 0
      );

    -- iot_events: read across evaluator/signed-in; INSERT operator/admin/system (simulated only); DELETE admin/system only
    GRANT SELECT, INSERT, DELETE ON TABLE public.iot_events TO plsd_app;
    CREATE POLICY plsd_app_select ON public.iot_events
      FOR SELECT TO plsd_app
      USING ((SELECT app_internal.actor_role()) IN ('evaluator', 'viewer', 'operator', 'admin', 'system'));
    CREATE POLICY plsd_app_insert ON public.iot_events
      FOR INSERT TO plsd_app
      WITH CHECK (
        (SELECT app_internal.actor_role()) IN ('operator', 'admin', 'system')
        AND simulated IS TRUE
      );
    CREATE POLICY plsd_app_delete ON public.iot_events
      FOR DELETE TO plsd_app
      USING ((SELECT app_internal.actor_role()) IN ('admin', 'system'));

    -- simulation_runs: read across evaluator/signed-in; INSERT operator/admin/system only (no UPDATE/DELETE)
    GRANT SELECT, INSERT ON TABLE public.simulation_runs TO plsd_app;
    CREATE POLICY plsd_app_select ON public.simulation_runs
      FOR SELECT TO plsd_app
      USING ((SELECT app_internal.actor_role()) IN ('evaluator', 'viewer', 'operator', 'admin', 'system'));
    CREATE POLICY plsd_app_insert ON public.simulation_runs
      FOR INSERT TO plsd_app
      WITH CHECK (
        (SELECT app_internal.actor_role()) IN ('operator', 'admin', 'system')
        AND pg_catalog.jsonb_typeof(params) = 'object'
      );

    -- forecasts: read across evaluator/signed-in; INSERT/DELETE strictly admin/system
    GRANT SELECT, INSERT, DELETE ON TABLE public.forecasts TO plsd_app;
    CREATE POLICY plsd_app_select ON public.forecasts
      FOR SELECT TO plsd_app
      USING ((SELECT app_internal.actor_role()) IN ('evaluator', 'viewer', 'operator', 'admin', 'system'));
    CREATE POLICY plsd_app_insert ON public.forecasts
      FOR INSERT TO plsd_app
      WITH CHECK ((SELECT app_internal.actor_role()) IN ('admin', 'system') AND value >= 0);
    CREATE POLICY plsd_app_delete ON public.forecasts
      FOR DELETE TO plsd_app
      USING ((SELECT app_internal.actor_role()) IN ('admin', 'system'));

    -- alerts / priority_scores / allocations: read across evaluator/signed-in; INSERT/DELETE operator/admin/system (baseline scope)
    FOREACH v_t IN ARRAY v_baseline_tables LOOP
      EXECUTE pg_catalog.format('GRANT SELECT, INSERT, DELETE ON TABLE public.%I TO plsd_app', v_t);
      EXECUTE pg_catalog.format(
        'CREATE POLICY plsd_app_select ON public.%I FOR SELECT TO plsd_app '
        'USING ((SELECT app_internal.actor_role()) IN (''evaluator'', ''viewer'', ''operator'', ''admin'', ''system''))',
        v_t
      );
      EXECUTE pg_catalog.format(
        'CREATE POLICY plsd_app_insert ON public.%I FOR INSERT TO plsd_app '
        'WITH CHECK ((SELECT app_internal.actor_role()) IN (''operator'', ''admin'', ''system'') AND scenario_key = ''baseline'')',
        v_t
      );
      EXECUTE pg_catalog.format(
        'CREATE POLICY plsd_app_delete ON public.%I FOR DELETE TO plsd_app '
        'USING ((SELECT app_internal.actor_role()) IN (''operator'', ''admin'', ''system'') AND scenario_key = ''baseline'')',
        v_t
      );
    END LOOP;

    FOREACH v_s IN ARRAY v_app_write_seqs LOOP
      EXECUTE pg_catalog.format('GRANT USAGE, SELECT ON SEQUENCE public.%I TO plsd_app', v_s);
    END LOOP;
  END IF;

  -- === `plsd_worker` grants & policies (ingestion & forecasting worker: ZERO users/simulation_runs access, ZERO DELETE on iot_events) ===
  IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'plsd_worker') THEN
    GRANT SELECT ON TABLE public.schema_migrations TO plsd_worker;
    CREATE POLICY plsd_worker_select ON public.schema_migrations
      FOR SELECT TO plsd_worker
      USING ((SELECT app_internal.actor_role()) = 'system');

    FOREACH v_t IN ARRAY v_ref_tables LOOP
      EXECUTE pg_catalog.format('GRANT SELECT ON TABLE public.%I TO plsd_worker', v_t);
      EXECUTE pg_catalog.format(
        'CREATE POLICY plsd_worker_select ON public.%I FOR SELECT TO plsd_worker '
        'USING ((SELECT app_internal.actor_role()) = ''system'')',
        v_t
      );
    END LOOP;

    GRANT INSERT ON TABLE public.audit_log TO plsd_worker;
    CREATE POLICY plsd_worker_insert ON public.audit_log
      FOR INSERT TO plsd_worker
      WITH CHECK ((SELECT app_internal.actor_role()) = 'system' AND outcome IN ('success', 'denied', 'failure'));

    GRANT SELECT, UPDATE ON TABLE public.inventory TO plsd_worker;
    CREATE POLICY plsd_worker_select ON public.inventory
      FOR SELECT TO plsd_worker
      USING ((SELECT app_internal.actor_role()) = 'system');
    CREATE POLICY plsd_worker_update ON public.inventory
      FOR UPDATE TO plsd_worker
      USING ((SELECT app_internal.actor_role()) = 'system')
      WITH CHECK ((SELECT app_internal.actor_role()) = 'system' AND stock >= 0);

    GRANT SELECT, INSERT ON TABLE public.iot_events TO plsd_worker;
    CREATE POLICY plsd_worker_select ON public.iot_events
      FOR SELECT TO plsd_worker
      USING ((SELECT app_internal.actor_role()) = 'system');
    CREATE POLICY plsd_worker_insert ON public.iot_events
      FOR INSERT TO plsd_worker
      WITH CHECK ((SELECT app_internal.actor_role()) = 'system' AND simulated IS TRUE);

    GRANT SELECT, INSERT, DELETE ON TABLE public.forecasts TO plsd_worker;
    CREATE POLICY plsd_worker_select ON public.forecasts
      FOR SELECT TO plsd_worker
      USING ((SELECT app_internal.actor_role()) = 'system');
    CREATE POLICY plsd_worker_insert ON public.forecasts
      FOR INSERT TO plsd_worker
      WITH CHECK ((SELECT app_internal.actor_role()) = 'system' AND value >= 0);
    CREATE POLICY plsd_worker_delete ON public.forecasts
      FOR DELETE TO plsd_worker
      USING ((SELECT app_internal.actor_role()) = 'system');

    FOREACH v_t IN ARRAY v_baseline_tables LOOP
      EXECUTE pg_catalog.format('GRANT SELECT, INSERT, DELETE ON TABLE public.%I TO plsd_worker', v_t);
      EXECUTE pg_catalog.format(
        'CREATE POLICY plsd_worker_select ON public.%I FOR SELECT TO plsd_worker '
        'USING ((SELECT app_internal.actor_role()) = ''system'')',
        v_t
      );
      EXECUTE pg_catalog.format(
        'CREATE POLICY plsd_worker_insert ON public.%I FOR INSERT TO plsd_worker '
        'WITH CHECK ((SELECT app_internal.actor_role()) = ''system'' AND scenario_key = ''baseline'')',
        v_t
      );
      EXECUTE pg_catalog.format(
        'CREATE POLICY plsd_worker_delete ON public.%I FOR DELETE TO plsd_worker '
        'USING ((SELECT app_internal.actor_role()) = ''system'' AND scenario_key = ''baseline'')',
        v_t
      );
    END LOOP;

    FOREACH v_s IN ARRAY v_worker_write_seqs LOOP
      EXECUTE pg_catalog.format('GRANT USAGE, SELECT ON SEQUENCE public.%I TO plsd_worker', v_s);
    END LOOP;
  END IF;
END $$;
