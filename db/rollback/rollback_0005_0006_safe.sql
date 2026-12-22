-- =============================================================================
-- Safe Containment-Preserving Rollback: Migrations 0006 and/or 0005 -> 0004
-- File: db/rollback/rollback_0005_0006_safe.sql
--
-- PURPOSE
--   Safely rolls back schema migrations 0006 (and/or 0005) to schema version
--   0004 while preserving strict PUBLIC / anon / authenticated lockdown and
--   100% of application data. Intended to replace the UNSAFE archived rollback
--   script that restored broad Data API grants and ran blind DROP ROLE.
--
--   THIS SCRIPT NEVER:
--     - Grants any privilege back to PUBLIC, anon, or authenticated.
--     - Depends on or exposes audit_backup_20261212 (or any backup schema).
--     - Drops plsd_app or plsd_worker (sets NOLOGIN and revokes grants instead).
--     - Reverts v_consumption_enriched to SECURITY DEFINER (keeps invoker mode).
--     - Deletes, truncates, or mutates any application data table.
--
-- PRECONDITIONS
--   1. Maintenance window active; application backends SUSPENDED so no active
--      writers or poolers reconnect during rollback.
--   2. Supabase Data API (PostgREST) DISABLED (exposed schemas empty).
--   3. Executed against the target database by the schema/database owner role
--      (e.g. `postgres` on hosted Supabase or `plsd_owner` on self-hosted PG).
--   4. `public.schema_migrations` exists with version '0004' applied and no
--      version higher than '0006'.
--   5. Either version '0005'/'0006' is recorded, OR partial 0005/0006 artifacts
--      (app_internal schema, plsd_* policies, plsd_app/plsd_worker) exist.
--   6. `plsd_app` and `plsd_worker` (if present) are NOT superusers and do NOT
--      own any database objects in any database (`pg_shdepend` deptype = 'o').
--   7. Required execution role holds CREATEROLE + ADMIN OPTION on plsd_app and
--      plsd_worker (if present) to disable LOGIN and harden role flags.
--
-- EXPECTED SCHEMA STATE
--   - Full 0006 state (versions 0001..0006 applied), OR
--   - Partial 0005-only state (versions 0001..0005 applied, 0006 rolled back), OR
--   - Partial manual execution state (0004 recorded, 0005/0006 artifacts left).
--
-- OPERATIONS PERFORMED (SINGLE ATOMIC TRANSACTION)
--   1. Acquires transactional advisory lock 7262026251 (same key as migrate.py)
--      with lock_timeout = '5s' and statement_timeout = '120s'.
--   2. Validates all preconditions; aborts cleanly before any mutation if any
--      prerequisite fails.
--   3. For existing `plsd_app` / `plsd_worker`:
--        - Hardens attributes (`NOLOGIN NOCREATEDB NOCREATEROLE NOBYPASSRLS`).
--        - Terminates active backend sessions if caller has pg_signal_backend
--          (emits NOTICE if insufficient_privilege).
--        - Revokes role memberships granted to/from these roles where permitted
--          (aborts if unable to revoke a SUPERUSER or BYPASSRLS membership).
--        - Revokes database, schema `public`, `app_internal`, all 18 app tables,
--          `v_consumption_enriched`, all 9 sequences, `spatial_ref_sys` (if
--          owned), and default ACL privileges for current_user.
--   4. Drops `plsd_%` RLS policies on the 18 app tables (and
--      `plsd_spatial_select` on `public.spatial_ref_sys` only if owned).
--   5. Disables RLS on the 18 app tables (and `spatial_ref_sys` only if owned)
--      ONLY AFTER re-asserting REVOKE ALL from PUBLIC, anon, authenticated.
--   6. Drops non-exposed schema `app_internal` CASCADE.
--   7. Keeps `public.v_consumption_enriched` at `security_invoker = true`.
--   8. Removes ONLY rows `version IN ('0005', '0006')` from
--      `public.schema_migrations` (leaving '0001'..'0004' intact).
--   9. Asserts postconditions (roles NOLOGIN, zero grants to PUBLIC/anon/
--      authenticated/plsd_app/plsd_worker, app_internal gone, schema = '0004',
--      v_consumption_enriched remains security_invoker=true).
--
-- POSTCONDITIONS
--   - `public.schema_migrations` has max(version) = '0004' with '0001'..'0004'
--     rows and checksums preserved unchanged.
--   - All 18 app tables have RLS disabled and ZERO privileges granted to
--     PUBLIC, anon, authenticated, plsd_app, or plsd_worker.
--   - `public.v_consumption_enriched` remains `security_invoker = true` with
--     ZERO privileges granted to PUBLIC, anon, authenticated, plsd_app, or
--     plsd_worker.
--   - `app_internal` schema no longer exists.
--   - `plsd_app` / `plsd_worker` remain present as locked NOLOGIN roles (zero
--     owned objects, zero app privileges) to avoid blind DROP ROLE hazards.
--   - All application data rows remain untouched.
--
-- COMPATIBLE BACKEND PAIRING (CRITICAL)
--   After rolling back to schema version '0004':
--     - Release `046ad7a` (expects '0006') MUST NOT run with AUTO_MIGRATE=1
--       (it would immediately re-apply 0005 and 0006) and refuses to start with
--       AUTO_MIGRATE=0 (`database schema is at version 0004 but this release needs 0006`).
--     - Redeploy compatible backend commit `7ae8532ffa296ed869f1c558392367c001d97bba`
--       configured with `AUTO_MIGRATE=0` and `DATABASE_URL` pointing to the
--       owner role (`postgres`), NOT `plsd_app`.
--     - Verify `/api/health/ready` returns HTTP 200 and `/api/health/detail`
--       reports `schema_version = "0004"` before resuming user traffic.
--
-- INTENTIONALLY UNTOUCHED
--   - `service_role` schema `USAGE` granted by 0005/0006 is left untouched so
--     hosted Supabase internal operations remain intact (Data API stays OFF).
--   - `st_estimatedextent` and extension-owned PostGIS object revokes made by
--     0005/0006 are intentionally NOT reverted. Keep Supabase Data API disabled.
--
-- FAILURE HANDLING & MANUAL RECOVERY
--   - Runs inside a single transaction with no autocommit side effects other
--     than `pg_terminate_backend` (which terminates sessions immediately even
--     if a later step rolls back — safe because backends are suspended).
--   - On ANY exception, PostgreSQL rolls back all DDL/DML/GRANT/ROLE changes
--     atomically and releases advisory lock 7262026251.
--   - If `lock_timeout` expires: confirm Render/workers/SQL tabs are stopped
--     and re-run the script.
--   - If `plsd_app`/`plsd_worker` own objects: inspect ownership with
--       SELECT d.datname, sh.classid::regclass, sh.objid
--       FROM pg_shdepend sh
--       LEFT JOIN pg_database d ON d.oid = sh.dbid
--       WHERE sh.deptype = 'o'
--         AND sh.refobjid IN (SELECT oid FROM pg_roles WHERE rolname IN ('plsd_app','plsd_worker'));
--     Reassign or drop those objects explicitly before retrying.
--   - If caller lacks `pg_signal_backend` on hosted Supabase: terminate lingering
--     `plsd_app`/`plsd_worker` sessions via the Supabase Dashboard before running.
--   - Optional manual role removal (ONLY after production recovery is verified
--     stable and backups confirmed): verify zero dependencies/grants in all
--     databases, then manually run `DROP ROLE plsd_worker; DROP ROLE plsd_app;`.
--   - Note: `st_estimatedextent` and extension-owned PostGIS object revokes
--     made by 0005/0006 are intentionally NOT reverted. Keep Supabase Data API
--     disabled.
-- =============================================================================

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';

-- Match backend/app/migrate.py ADVISORY_LOCK_KEY so concurrent migrations cannot race.
SELECT pg_catalog.pg_advisory_xact_lock(7262026251);

-- ---------------------------------------------------------------------------
-- 1. Precondition validation (read-only checks; fail closed before mutating)
-- ---------------------------------------------------------------------------
DO $$
DECLARE
  v_app_tables text[] := ARRAY[
    'alerts','allocations','audit_log','consumption','depots','forecasts',
    'inventory','iot_events','locations','priority_scores','routes',
    'schema_migrations','simulation_runs','supplies','terrain','users',
    'vehicles','weather'
  ];
  v_app_seqs text[] := ARRAY[
    'alerts_id_seq','allocations_id_seq','audit_log_id_seq',
    'consumption_id_seq','forecasts_id_seq','iot_events_id_seq',
    'priority_scores_id_seq','simulation_runs_id_seq','users_id_seq'
  ];
  v_missing        text;
  v_max_ver        text;
  v_has_0004       boolean;
  v_has_0005       boolean;
  v_has_0006       boolean;
  v_has_artifacts  boolean;
  v_role           text;
  v_rolsuper       boolean;
  v_owned_count    bigint;
  v_non_numeric    text;
BEGIN
  IF pg_catalog.to_regclass('public.schema_migrations') IS NULL THEN
    RAISE EXCEPTION 'rollback_0005_0006_safe: precondition failed — public.schema_migrations does not exist';
  END IF;

  -- Ensure all version strings are numeric before integer comparison.
  SELECT version INTO v_non_numeric
  FROM public.schema_migrations
  WHERE version !~ '^[0-9]{4}$'
  LIMIT 1;
  IF v_non_numeric IS NOT NULL THEN
    RAISE EXCEPTION 'rollback_0005_0006_safe: precondition failed — unexpected non-4-digit migration version %', v_non_numeric;
  END IF;

  SELECT
    max(version),
    coalesce(bool_or(version = '0004'), false),
    coalesce(bool_or(version = '0005'), false),
    coalesce(bool_or(version = '0006'), false)
  INTO v_max_ver, v_has_0004, v_has_0005, v_has_0006
  FROM public.schema_migrations;

  IF NOT coalesce(v_has_0004, false) THEN
    RAISE EXCEPTION 'rollback_0005_0006_safe: precondition failed — baseline version 0004 is missing (max=%)', coalesce(v_max_ver, 'none');
  END IF;

  IF v_max_ver::integer > 6 THEN
    RAISE EXCEPTION 'rollback_0005_0006_safe: precondition failed — schema version % is newer than 0006; refusing to roll back', v_max_ver;
  END IF;

  -- Ensure expected 0004 tables, view, and sequences exist before proceeding.
  FOREACH v_missing IN ARRAY v_app_tables LOOP
    IF pg_catalog.to_regclass(pg_catalog.format('public.%I', v_missing)) IS NULL THEN
      RAISE EXCEPTION 'rollback_0005_0006_safe: precondition failed — expected table public.% is missing', v_missing;
    END IF;
  END LOOP;

  IF pg_catalog.to_regclass('public.v_consumption_enriched') IS NULL THEN
    RAISE EXCEPTION 'rollback_0005_0006_safe: precondition failed — expected view public.v_consumption_enriched is missing';
  END IF;

  FOREACH v_missing IN ARRAY v_app_seqs LOOP
    IF pg_catalog.to_regclass(pg_catalog.format('public.%I', v_missing)) IS NULL THEN
      RAISE EXCEPTION 'rollback_0005_0006_safe: precondition failed — expected sequence public.% is missing', v_missing;
    END IF;
  END LOOP;

  -- Detect 0005/0006 artifacts so partial manual runs can still be cleaned up,
  -- while a completely clean 0004 DB fails closed ("nothing to roll back").
  v_has_artifacts :=
    EXISTS (SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname = 'app_internal')
    OR EXISTS (
      SELECT 1 FROM pg_catalog.pg_policies
      WHERE schemaname = 'public' AND policyname LIKE 'plsd\_%' ESCAPE '\'
    )
    OR EXISTS (
      SELECT 1 FROM pg_catalog.pg_roles WHERE rolname IN ('plsd_app', 'plsd_worker')
    );

  IF NOT (v_has_0005 OR v_has_0006 OR v_has_artifacts) THEN
    RAISE EXCEPTION 'rollback_0005_0006_safe: nothing to roll back — schema is already at 0004 with no 0005/0006 artifacts';
  END IF;

  -- Validate dedicated runtime roles are safe to lock down (no SUPERUSER, no owned objects).
  FOREACH v_role IN ARRAY ARRAY['plsd_app', 'plsd_worker'] LOOP
    SELECT rolsuper INTO v_rolsuper
    FROM pg_catalog.pg_roles
    WHERE rolname = v_role;

    IF FOUND THEN
      IF v_rolsuper THEN
        RAISE EXCEPTION 'rollback_0005_0006_safe: precondition failed — role % has SUPERUSER; refusing to alter', v_role;
      END IF;

      SELECT count(*) INTO v_owned_count
      FROM pg_catalog.pg_shdepend sh
      JOIN pg_catalog.pg_roles r ON r.oid = sh.refobjid
      WHERE r.rolname = v_role
        AND sh.deptype = 'o';

      IF v_owned_count > 0 THEN
        RAISE EXCEPTION 'rollback_0005_0006_safe: precondition failed — role % owns % database object(s) across the cluster; reassign/drop them manually before rollback', v_role, v_owned_count;
      END IF;
    END IF;
  END LOOP;
END $$;

-- ---------------------------------------------------------------------------
-- 2. Lock down runtime roles (NOLOGIN, terminate sessions, revoke memberships
--    and all database/schema/object/default privileges — NEVER DROP ROLE)
-- ---------------------------------------------------------------------------
DO $$
DECLARE
  v_app_tables text[] := ARRAY[
    'alerts','allocations','audit_log','consumption','depots','forecasts',
    'inventory','iot_events','locations','priority_scores','routes',
    'schema_migrations','simulation_runs','supplies','terrain','users',
    'vehicles','weather'
  ];
  v_app_seqs text[] := ARRAY[
    'alerts_id_seq','allocations_id_seq','audit_log_id_seq',
    'consumption_id_seq','forecasts_id_seq','iot_events_id_seq',
    'priority_scores_id_seq','simulation_runs_id_seq','users_id_seq'
  ];
  v_role            text;
  v_t               text;
  v_s               text;
  v_cur_db          text := pg_catalog.current_database();
  v_mem             record;
  v_term_count      integer;
  v_spatial_owned   boolean;
BEGIN
  FOREACH v_role IN ARRAY ARRAY['plsd_app', 'plsd_worker'] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = v_role) THEN
      CONTINUE;
    END IF;

    -- Disable login and privileged flags atomically inside the transaction.
    BEGIN
      EXECUTE pg_catalog.format(
        'ALTER ROLE %I NOLOGIN NOCREATEDB NOCREATEROLE NOBYPASSRLS',
        v_role
      );
    EXCEPTION
      WHEN insufficient_privilege THEN
        RAISE EXCEPTION 'rollback_0005_0006_safe: cannot lock role % as % (missing CREATEROLE/ADMIN OPTION)', v_role, current_user;
    END;

    -- Terminate active sessions for this role so subsequent DDL cannot stall.
    BEGIN
      v_term_count := 0;
      FOR v_mem IN
        SELECT pid
        FROM pg_catalog.pg_stat_activity
        WHERE usename = v_role
          AND pid <> pg_catalog.pg_backend_pid()
      LOOP
        PERFORM pg_catalog.pg_terminate_backend(v_mem.pid);
        v_term_count := v_term_count + 1;
      END LOOP;
      IF v_term_count > 0 THEN
        RAISE NOTICE 'rollback_0005_0006_safe: terminated % active session(s) for role %', v_term_count, v_role;
      END IF;
    EXCEPTION
      WHEN insufficient_privilege THEN
        RAISE NOTICE 'rollback_0005_0006_safe: insufficient_privilege to terminate sessions for % as %; ensure all % connections are stopped externally', v_role, current_user, v_role;
    END;

    -- Revoke memberships GRANTED TO plsd_app / plsd_worker (parent roles).
    FOR v_mem IN
      SELECT pr.rolname AS parent_role, (pr.rolsuper OR pr.rolbypassrls) AS is_privileged
      FROM pg_catalog.pg_auth_members am
      JOIN pg_catalog.pg_roles mr ON mr.oid = am.member
      JOIN pg_catalog.pg_roles pr ON pr.oid = am.roleid
      WHERE mr.rolname = v_role
    LOOP
      BEGIN
        EXECUTE pg_catalog.format('REVOKE %I FROM %I', v_mem.parent_role, v_role);
      EXCEPTION
        WHEN insufficient_privilege THEN
          IF v_mem.is_privileged THEN
            RAISE EXCEPTION 'rollback_0005_0006_safe: cannot revoke privileged role % from % as %', v_mem.parent_role, v_role, current_user;
          END IF;
          RAISE NOTICE 'rollback_0005_0006_safe: could not revoke membership % from % as %', v_mem.parent_role, v_role, current_user;
      END;
    END LOOP;

    -- Revoke memberships OF plsd_app / plsd_worker granted to other roles
    -- (excluding current_user so the operator retains ADMIN OPTION for recovery/cleanup).
    FOR v_mem IN
      SELECT mr.rolname AS child_role
      FROM pg_catalog.pg_auth_members am
      JOIN pg_catalog.pg_roles pr ON pr.oid = am.roleid
      JOIN pg_catalog.pg_roles mr ON mr.oid = am.member
      WHERE pr.rolname = v_role
        AND mr.rolname <> current_user
    LOOP
      BEGIN
        EXECUTE pg_catalog.format('REVOKE %I FROM %I', v_role, v_mem.child_role);
      EXCEPTION
        WHEN insufficient_privilege THEN
          RAISE NOTICE 'rollback_0005_0006_safe: could not revoke % from member role % as %', v_role, v_mem.child_role, current_user;
      END;
    END LOOP;

    -- Revoke direct database privileges.
    BEGIN
      EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON DATABASE %I FROM %I', v_cur_db, v_role);
    EXCEPTION
      WHEN insufficient_privilege THEN
        RAISE NOTICE 'rollback_0005_0006_safe: could not revoke database privileges on % from % as %', v_cur_db, v_role, current_user;
    END;

    -- Revoke default privileges granted to runtime roles by current_user.
    EXECUTE pg_catalog.format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM %I', v_role);
    EXECUTE pg_catalog.format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM %I', v_role);
    EXECUTE pg_catalog.format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM %I', v_role);

    -- Revoke schema-level privileges.
    IF EXISTS (SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname = 'app_internal') THEN
      EXECUTE pg_catalog.format('REVOKE ALL ON SCHEMA app_internal FROM %I', v_role);
      IF pg_catalog.to_regprocedure('app_internal.actor_role()') IS NOT NULL THEN
        EXECUTE pg_catalog.format('REVOKE ALL ON FUNCTION app_internal.actor_role() FROM %I', v_role);
      END IF;
      IF pg_catalog.to_regprocedure('app_internal.actor_id()') IS NOT NULL THEN
        EXECUTE pg_catalog.format('REVOKE ALL ON FUNCTION app_internal.actor_id() FROM %I', v_role);
      END IF;
      IF pg_catalog.to_regprocedure('app_internal.auth_username()') IS NOT NULL THEN
        EXECUTE pg_catalog.format('REVOKE ALL ON FUNCTION app_internal.auth_username() FROM %I', v_role);
      END IF;
    END IF;
    EXECUTE pg_catalog.format('REVOKE ALL ON SCHEMA public FROM %I', v_role);

    -- Revoke privileges on all 18 app tables, view, and 9 sequences.
    FOREACH v_t IN ARRAY v_app_tables LOOP
      EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON TABLE public.%I FROM %I', v_t, v_role);
    END LOOP;
    EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON TABLE public.v_consumption_enriched FROM %I', v_role);
    FOREACH v_s IN ARRAY v_app_seqs LOOP
      EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON SEQUENCE public.%I FROM %I', v_s, v_role);
    END LOOP;

    -- Revoke spatial_ref_sys SELECT only if caller owns it (Supabase extension ownership safe).
    IF pg_catalog.to_regclass('public.spatial_ref_sys') IS NOT NULL THEN
      SELECT (r.rolsuper OR pg_catalog.pg_has_role(current_user, c.relowner, 'MEMBER'))
        INTO v_spatial_owned
      FROM pg_catalog.pg_class c
      JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
      JOIN pg_catalog.pg_roles r ON r.rolname = current_user
      WHERE n.nspname = 'public' AND c.relname = 'spatial_ref_sys';

      IF coalesce(v_spatial_owned, false) THEN
        BEGIN
          EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON TABLE public.spatial_ref_sys FROM %I', v_role);
        EXCEPTION
          WHEN insufficient_privilege THEN
            RAISE NOTICE 'rollback_0005_0006_safe: could not revoke privileges on public.spatial_ref_sys from % as %', v_role, current_user;
        END;
      END IF;
    END IF;
  END LOOP;
END $$;

-- ---------------------------------------------------------------------------
-- 3. Re-assert strict PUBLIC / anon / authenticated lockdown BEFORE disabling RLS
--    (never restores broad Data API grants)
-- ---------------------------------------------------------------------------
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

DO $$
DECLARE
  v_app_tables text[] := ARRAY[
    'alerts','allocations','audit_log','consumption','depots','forecasts',
    'inventory','iot_events','locations','priority_scores','routes',
    'schema_migrations','simulation_runs','supplies','terrain','users',
    'vehicles','weather'
  ];
  v_app_seqs text[] := ARRAY[
    'alerts_id_seq','allocations_id_seq','audit_log_id_seq',
    'consumption_id_seq','forecasts_id_seq','iot_events_id_seq',
    'priority_scores_id_seq','simulation_runs_id_seq','users_id_seq'
  ];
  v_t text;
  v_s text;
  v_r text;
BEGIN
  IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname IN ('anon', 'authenticated')) THEN
    REVOKE ALL ON SCHEMA public FROM PUBLIC, anon, authenticated;
    EXECUTE pg_catalog.format('GRANT USAGE ON SCHEMA public TO %I', current_user);
  END IF;

  FOREACH v_r IN ARRAY ARRAY['PUBLIC', 'anon', 'authenticated'] LOOP
    IF v_r = 'PUBLIC' OR EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = v_r) THEN
      EXECUTE pg_catalog.format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM %s', v_r);
      EXECUTE pg_catalog.format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM %s', v_r);
      EXECUTE pg_catalog.format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM %s', v_r);
    END IF;
  END LOOP;

  FOREACH v_t IN ARRAY v_app_tables LOOP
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

  FOREACH v_s IN ARRAY v_app_seqs LOOP
    EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON SEQUENCE public.%I FROM PUBLIC', v_s);
    FOREACH v_r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
      IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = v_r) THEN
        EXECUTE pg_catalog.format('REVOKE ALL PRIVILEGES ON SEQUENCE public.%I FROM %I', v_s, v_r);
      END IF;
    END LOOP;
  END LOOP;
END $$;

-- ---------------------------------------------------------------------------
-- 4. Drop plsd_* RLS policies, disable RLS on app tables, and drop app_internal
--    (v_consumption_enriched intentionally stays security_invoker = true)
-- ---------------------------------------------------------------------------
DO $$
DECLARE
  v_app_tables text[] := ARRAY[
    'alerts','allocations','audit_log','consumption','depots','forecasts',
    'inventory','iot_events','locations','priority_scores','routes',
    'schema_migrations','simulation_runs','supplies','terrain','users',
    'vehicles','weather'
  ];
  v_t             text;
  v_pol           text;
  v_extra_pol     text;
  v_spatial_owned boolean;
BEGIN
  FOREACH v_t IN ARRAY v_app_tables LOOP
    FOR v_pol IN
      SELECT policyname
      FROM pg_catalog.pg_policies
      WHERE schemaname = 'public'
        AND tablename = v_t
        AND policyname LIKE 'plsd\_%' ESCAPE '\'
    LOOP
      EXECUTE pg_catalog.format('DROP POLICY IF EXISTS %I ON public.%I', v_pol, v_t);
    END LOOP;

    FOR v_extra_pol IN
      SELECT policyname
      FROM pg_catalog.pg_policies
      WHERE schemaname = 'public'
        AND tablename = v_t
        AND policyname NOT LIKE 'plsd\_%' ESCAPE '\'
    LOOP
      RAISE NOTICE 'rollback_0005_0006_safe: non-plsd policy % remains on public.% (RLS will be disabled; review manually)', v_extra_pol, v_t;
    END LOOP;

    EXECUTE pg_catalog.format('ALTER TABLE public.%I DISABLE ROW LEVEL SECURITY', v_t);
  END LOOP;

  IF pg_catalog.to_regclass('public.spatial_ref_sys') IS NOT NULL THEN
    SELECT (r.rolsuper OR pg_catalog.pg_has_role(current_user, c.relowner, 'MEMBER'))
      INTO v_spatial_owned
    FROM pg_catalog.pg_class c
    JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
    JOIN pg_catalog.pg_roles r ON r.rolname = current_user
    WHERE n.nspname = 'public' AND c.relname = 'spatial_ref_sys';

    IF coalesce(v_spatial_owned, false) THEN
      BEGIN
        DROP POLICY IF EXISTS plsd_spatial_select ON public.spatial_ref_sys;
        ALTER TABLE public.spatial_ref_sys DISABLE ROW LEVEL SECURITY;
      EXCEPTION
        WHEN insufficient_privilege THEN
          RAISE NOTICE 'rollback_0005_0006_safe: cannot modify RLS on extension-owned public.spatial_ref_sys as %', current_user;
      END;
    ELSE
      RAISE NOTICE 'rollback_0005_0006_safe: skipping public.spatial_ref_sys policy/RLS rollback (not owned by %)', current_user;
    END IF;
  END IF;
END $$;

DROP SCHEMA IF EXISTS app_internal CASCADE;

-- Defense in depth: explicitly keep v_consumption_enriched as SECURITY INVOKER.
ALTER VIEW public.v_consumption_enriched SET (security_invoker = true);

-- ---------------------------------------------------------------------------
-- 5. Revert ONLY 0005 and 0006 migration history rows (preserve 0001..0004)
-- ---------------------------------------------------------------------------
DELETE FROM public.schema_migrations
WHERE version IN ('0005', '0006');

-- ---------------------------------------------------------------------------
-- 6. Postcondition assertions (fail the whole transaction on any discrepancy)
-- ---------------------------------------------------------------------------
DO $$
DECLARE
  v_app_tables text[] := ARRAY[
    'alerts','allocations','audit_log','consumption','depots','forecasts',
    'inventory','iot_events','locations','priority_scores','routes',
    'schema_migrations','simulation_runs','supplies','terrain','users',
    'vehicles','weather'
  ];
  v_app_seqs text[] := ARRAY[
    'alerts_id_seq','allocations_id_seq','audit_log_id_seq',
    'consumption_id_seq','forecasts_id_seq','iot_events_id_seq',
    'priority_scores_id_seq','simulation_runs_id_seq','users_id_seq'
  ];
  v_t          text;
  v_s          text;
  v_r          text;
  v_max_ver    text;
  v_bad_acl    text;
  v_opts       text[];
  v_pol_left   integer;
  v_mem_left   text;
  v_priv_list  text := CASE
    WHEN pg_catalog.current_setting('server_version_num')::integer >= 170000
      THEN 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER, MAINTAIN'
    ELSE 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER'
  END;
BEGIN
  -- 6a. Migration history restored to exactly 0004 (0005/0006 removed).
  SELECT max(version) INTO v_max_ver FROM public.schema_migrations;
  IF v_max_ver IS DISTINCT FROM '0004' THEN
    RAISE EXCEPTION 'rollback_0005_0006_safe: postcondition failed — max(schema_migrations.version) is %, expected 0004', coalesce(v_max_ver, 'none');
  END IF;

  -- 6b. app_internal removed.
  IF EXISTS (SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname = 'app_internal') THEN
    RAISE EXCEPTION 'rollback_0005_0006_safe: postcondition failed — schema app_internal still exists';
  END IF;

  -- 6c. v_consumption_enriched remains security_invoker=true.
  SELECT c.reloptions INTO v_opts
  FROM pg_catalog.pg_class c
  JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
  WHERE n.nspname = 'public' AND c.relname = 'v_consumption_enriched';
  IF v_opts IS NULL OR NOT ('security_invoker=true' = ANY(v_opts)) THEN
    RAISE EXCEPTION 'rollback_0005_0006_safe: postcondition failed — v_consumption_enriched is not security_invoker=true';
  END IF;

  -- 6d. App tables have RLS disabled and zero remaining plsd_* policies.
  SELECT count(*) INTO v_pol_left
  FROM pg_catalog.pg_policies
  WHERE schemaname = 'public'
    AND tablename = ANY(v_app_tables)
    AND policyname LIKE 'plsd\_%' ESCAPE '\';
  IF v_pol_left > 0 THEN
    RAISE EXCEPTION 'rollback_0005_0006_safe: postcondition failed — % plsd_* policy/policies remain on app tables', v_pol_left;
  END IF;

  FOREACH v_t IN ARRAY v_app_tables LOOP
    IF EXISTS (
      SELECT 1
      FROM pg_catalog.pg_class c
      JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
      WHERE n.nspname = 'public' AND c.relname = v_t AND c.relrowsecurity IS TRUE
    ) THEN
      RAISE EXCEPTION 'rollback_0005_0006_safe: postcondition failed — RLS still enabled on public.%', v_t;
    END IF;
  END LOOP;

  -- 6e. Runtime roles (if present) are NOLOGIN / NOBYPASSRLS and hold no direct app ACLs.
  FOREACH v_r IN ARRAY ARRAY['plsd_app', 'plsd_worker'] LOOP
    IF EXISTS (
      SELECT 1 FROM pg_catalog.pg_roles
      WHERE rolname = v_r
        AND (rolcanlogin OR rolsuper OR rolcreatedb OR rolcreaterole OR rolbypassrls)
    ) THEN
      RAISE EXCEPTION 'rollback_0005_0006_safe: postcondition failed — role % still has login or elevated attributes', v_r;
    END IF;

    IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = v_r) THEN
      SELECT c.relname INTO v_bad_acl
      FROM pg_catalog.pg_class c
      JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
      CROSS JOIN LATERAL pg_catalog.aclexplode(c.relacl) acl
      JOIN pg_catalog.pg_roles gr ON gr.oid = acl.grantee
      WHERE n.nspname = 'public'
        AND c.relname = ANY(v_app_tables || ARRAY['v_consumption_enriched'] || v_app_seqs)
        AND gr.rolname = v_r
      LIMIT 1;
      IF v_bad_acl IS NOT NULL THEN
        RAISE EXCEPTION 'rollback_0005_0006_safe: postcondition failed — direct ACL still present on public.% for %', v_bad_acl, v_r;
      END IF;

      IF EXISTS (
        SELECT 1
        FROM pg_catalog.pg_namespace n
        CROSS JOIN LATERAL pg_catalog.aclexplode(n.nspacl) acl
        JOIN pg_catalog.pg_roles gr ON gr.oid = acl.grantee
        WHERE n.nspname = 'public' AND gr.rolname = v_r
      ) THEN
        RAISE EXCEPTION 'rollback_0005_0006_safe: postcondition failed — schema public ACL still present for %', v_r;
      END IF;

      IF EXISTS (
        SELECT 1
        FROM pg_catalog.pg_database d
        CROSS JOIN LATERAL pg_catalog.aclexplode(d.datacl) acl
        JOIN pg_catalog.pg_roles gr ON gr.oid = acl.grantee
        WHERE d.datname = pg_catalog.current_database() AND gr.rolname = v_r
      ) THEN
        RAISE EXCEPTION 'rollback_0005_0006_safe: postcondition failed — direct database ACL still present for %', v_r;
      END IF;

      -- Ensure no parent role memberships survived (catches PG 16/17 grantor warnings).
      SELECT pr.rolname INTO v_mem_left
      FROM pg_catalog.pg_auth_members am
      JOIN pg_catalog.pg_roles mr ON mr.oid = am.member
      JOIN pg_catalog.pg_roles pr ON pr.oid = am.roleid
      WHERE mr.rolname = v_r
      LIMIT 1;
      IF v_mem_left IS NOT NULL THEN
        RAISE EXCEPTION 'rollback_0005_0006_safe: postcondition failed — role % is still a member of %', v_r, v_mem_left;
      END IF;
    END IF;
  END LOOP;

  -- 6f. Zero PUBLIC / anon / authenticated privileges on app tables, view, or sequences.
  IF EXISTS (
    SELECT 1
    FROM pg_catalog.pg_namespace n
    CROSS JOIN LATERAL pg_catalog.aclexplode(coalesce(n.nspacl, pg_catalog.acldefault('n', n.nspowner))) acl
    WHERE n.nspname = 'public'
      AND acl.grantee = 0
      AND acl.privilege_type = 'CREATE'
  ) THEN
    RAISE EXCEPTION 'rollback_0005_0006_safe: postcondition failed — PUBLIC still holds CREATE on schema public';
  END IF;

  FOREACH v_r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = v_r) THEN
      IF pg_catalog.has_schema_privilege(v_r, 'public', 'USAGE, CREATE') THEN
        RAISE EXCEPTION 'rollback_0005_0006_safe: postcondition failed — % still holds privileges on schema public', v_r;
      END IF;
      FOREACH v_t IN ARRAY v_app_tables || ARRAY['v_consumption_enriched'] LOOP
        IF pg_catalog.has_table_privilege(v_r, pg_catalog.format('public.%I', v_t), v_priv_list) THEN
          RAISE EXCEPTION 'rollback_0005_0006_safe: postcondition failed — % still holds privileges on public.%', v_r, v_t;
        END IF;
      END LOOP;
      FOREACH v_s IN ARRAY v_app_seqs LOOP
        IF pg_catalog.has_sequence_privilege(v_r, pg_catalog.format('public.%I', v_s), 'USAGE, SELECT, UPDATE') THEN
          RAISE EXCEPTION 'rollback_0005_0006_safe: postcondition failed — % still holds privileges on sequence public.%', v_r, v_s;
        END IF;
      END LOOP;
    END IF;
  END LOOP;

  -- Ensure current_user default ACLs on schema public grant nothing to PUBLIC, anon, authenticated, plsd_app, or plsd_worker.
  SELECT coalesce(gr.rolname, 'PUBLIC') INTO v_bad_acl
  FROM pg_catalog.pg_default_acl da
  JOIN pg_catalog.pg_namespace n ON n.oid = da.defaclnamespace
  JOIN pg_catalog.pg_roles own ON own.oid = da.defaclrole
  CROSS JOIN LATERAL pg_catalog.aclexplode(da.defaclacl) acl
  LEFT JOIN pg_catalog.pg_roles gr ON gr.oid = acl.grantee
  WHERE own.rolname = current_user
    AND n.nspname = 'public'
    AND da.defaclobjtype IN ('r', 'S', 'f')
    AND (acl.grantee = 0 OR gr.rolname IN ('anon', 'authenticated', 'plsd_app', 'plsd_worker'))
  LIMIT 1;
  IF v_bad_acl IS NOT NULL THEN
    RAISE EXCEPTION 'rollback_0005_0006_safe: postcondition failed — default ACL on schema public still grants privileges to %', v_bad_acl;
  END IF;

  -- PUBLIC (grantee oid = 0) must have zero ACLs on app tables, view, or sequences.
  SELECT c.relname INTO v_bad_acl
  FROM pg_catalog.pg_class c
  JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
  CROSS JOIN LATERAL pg_catalog.aclexplode(c.relacl) acl
  WHERE n.nspname = 'public'
    AND c.relname = ANY(v_app_tables || ARRAY['v_consumption_enriched'] || v_app_seqs)
    AND acl.grantee = 0
  LIMIT 1;
  IF v_bad_acl IS NOT NULL THEN
    RAISE EXCEPTION 'rollback_0005_0006_safe: postcondition failed — PUBLIC ACL still present on public.%', v_bad_acl;
  END IF;
END $$;

COMMIT;
