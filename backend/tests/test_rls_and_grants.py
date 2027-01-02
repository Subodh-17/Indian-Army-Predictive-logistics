"""RLS, privilege-tier, view security_invoker, Data API deny-by-default, and FastAPI role isolation tests (migrations 0005 & 0006)."""

from __future__ import annotations

import re
import secrets
import uuid
from contextlib import contextmanager
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import config, migrate

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"

ALL_APP_TABLES = (
    "alerts",
    "allocations",
    "audit_log",
    "consumption",
    "depots",
    "forecasts",
    "inventory",
    "iot_events",
    "locations",
    "priority_scores",
    "routes",
    "schema_migrations",
    "simulation_runs",
    "supplies",
    "terrain",
    "users",
    "vehicles",
    "weather",
)

ALL_SEQUENCES = (
    "alerts_id_seq",
    "allocations_id_seq",
    "audit_log_id_seq",
    "consumption_id_seq",
    "forecasts_id_seq",
    "iot_events_id_seq",
    "priority_scores_id_seq",
    "simulation_runs_id_seq",
    "users_id_seq",
)


def _admin_dsn() -> str:
    u = config.DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")
    return re.sub(r"/[^/?]+(\?.*)?$", "/postgres", u)


@contextmanager
def _role_snapshot():
    """Save and restore cluster-global plsd_app / plsd_worker state around scratch tests."""
    saved: dict[str, tuple[bool, bool] | None] = {}
    with psycopg.connect(_admin_dsn(), autocommit=True) as c:
        for r in ("plsd_app", "plsd_worker"):
            row = c.execute("SELECT rolcanlogin, rolbypassrls FROM pg_catalog.pg_roles WHERE rolname = %s", (r,)).fetchone()
            saved[r] = tuple(row) if row is not None else None
    try:
        yield saved
    finally:
        with psycopg.connect(_admin_dsn(), autocommit=True) as c:
            for r, prev in saved.items():
                if prev is None:
                    c.execute(f"DROP ROLE IF EXISTS {r}")
                else:
                    login_kw = "LOGIN" if prev[0] else "NOLOGIN"
                    bypass_kw = "BYPASSRLS" if prev[1] else "NOBYPASSRLS"
                    if c.execute("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = %s", (r,)).fetchone():
                        c.execute(f"ALTER ROLE {r} {login_kw} {bypass_kw}")


@pytest.fixture()
def hardened_scratch(db_available):
    if not db_available:
        pytest.skip("no test database server")
    name = "logistics_rls_scratch_" + uuid.uuid4().hex[:8]
    with _role_snapshot():
        try:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute(f'CREATE DATABASE "{name}"')
        except psycopg.Error as e:
            pytest.skip(f"cannot create scratch database: {type(e).__name__}")
        url = re.sub(r"/[^/?]+(\?.*)?$", f"/{name}", config.DATABASE_URL)
        migrate.migrate(url, MIGRATIONS)
        migrate.seed_scenario(url)
        try:
            yield url
        finally:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def test_migration_0005_and_0006_enable_rls_and_ban_always_true_policies(hardened_scratch):
    with psycopg.connect(_admin_dsn(), autocommit=True) as ac:
        for rname in ("plsd_app", "plsd_worker"):
            if not ac.execute("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = %s", (rname,)).fetchone():
                ac.execute(f"CREATE ROLE {rname} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS")
    with psycopg.connect(migrate.dsn_of(hardened_scratch), autocommit=True) as c:
        c.execute((MIGRATIONS / "0006_supabase_rls_and_role_hardening.sql").read_text(encoding="utf-8"))
        rows = c.execute(
            "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity "
            "FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relname = ANY(%s) ORDER BY c.relname",
            (list(ALL_APP_TABLES + ("spatial_ref_sys",)),),
        ).fetchall()
        assert len(rows) == 19
        assert all(r[1] is True and r[2] is False for r in rows), f"Unexpected RLS flags: {rows}"

        opts = c.execute(
            "SELECT reloptions FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relname = 'v_consumption_enriched'"
        ).fetchone()[0]
        assert opts and "security_invoker=true" in opts

        # Zero policies in public may use blanket USING (true) / WITH CHECK (true)
        pols = c.execute(
            "SELECT tablename, policyname, cmd, qual, with_check FROM pg_catalog.pg_policies WHERE schemaname = 'public' ORDER BY tablename, policyname"
        ).fetchall()
        assert len(pols) >= 20
        for tablename, policyname, cmd, qual, with_check in pols:
            assert (qual or "").strip().lower() != "true", f"Blanket USING (true) on {tablename}.{policyname} ({cmd})"
            assert (with_check or "").strip().lower() != "true", f"Blanket WITH CHECK (true) on {tablename}.{policyname} ({cmd})"

        # Helper functions in private schema must be INVOKER and uncallable by PUBLIC
        fns = c.execute(
            "SELECT p.proname, p.prosecdef "
            "FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname = 'app_internal' ORDER BY p.proname"
        ).fetchall()
        assert fns == [("actor_id", False), ("actor_role", False), ("auth_username", False)]
        for fn in ("app_internal.actor_role()", "app_internal.actor_id()", "app_internal.auth_username()"):
            assert c.execute("SELECT has_function_privilege('public', %s, 'EXECUTE')", (fn,)).fetchone()[0] is False
        assert c.execute("SELECT has_schema_privilege('public', 'app_internal', 'USAGE,CREATE')").fetchone()[0] is False
        # Verify helper functions safely evaluate under edge inputs (empty, bogus, huge digits) without type/overflow errors
        c.execute("SELECT pg_catalog.set_config('app.actor_id', '999999999999999999', false)")
        assert c.execute("SELECT app_internal.actor_id()").fetchone()[0] is None
        c.execute("SELECT pg_catalog.set_config('app.actor_id', '', false)")


def test_least_privilege_runtime_role_tiers_and_postgis_work(hardened_scratch):
    role = "plsd_rls_" + uuid.uuid4().hex[:8]
    pw = "Pw-" + uuid.uuid4().hex
    with psycopg.connect(_admin_dsn(), autocommit=True) as c:
        c.execute(f"CREATE ROLE {role} LOGIN PASSWORD '{pw}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS")
    migrate.grant_app_privileges(role, hardened_scratch)
    app_url = re.sub(r"//[^@]+@", f"//{role}:{pw}@", hardened_scratch)

    try:
        with psycopg.connect(migrate.dsn_of(app_url), autocommit=False) as c:
            attrs = c.execute(
                "SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole FROM pg_catalog.pg_roles WHERE rolname = %s",
                (role,),
            ).fetchone()
            assert attrs == (False, False, False, False)

            # Deny-by-default: without app.actor_role, reads return 0 rows (including security_invoker view) & writes fail
            assert c.execute("SELECT count(*) FROM public.locations").fetchone()[0] == 0
            assert c.execute("SELECT count(*) FROM public.users").fetchone()[0] == 0
            assert c.execute("SELECT count(*) FROM public.audit_log").fetchone()[0] == 0
            assert c.execute("SELECT count(*) FROM public.v_consumption_enriched").fetchone()[0] == 0
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute("INSERT INTO public.users (username, password_hash, role) VALUES ('noctx', 'h', 'viewer')")
            c.rollback()

            # Under trusted system context, reads, PostGIS operations, GiST index plans, and tier writes succeed
            c.execute("SELECT pg_catalog.set_config('app.actor_role', 'system', true)")
            assert c.execute("SELECT count(*) FROM public.locations").fetchone()[0] == 8
            assert c.execute("SELECT count(*) FROM public.v_consumption_enriched").fetchone()[0] == 5500
            assert (
                c.execute("SELECT ST_X(ST_Transform(geom, 3857)), ST_Y(geom), ST_AsGeoJSON(geom) FROM public.locations WHERE id='Base_01'").fetchone()
                is not None
            )
            assert (
                c.execute("SELECT ST_X(ST_StartPoint(ST_Transform(geom, 3857))), ST_Length(Geography(geom)) FROM public.routes ORDER BY id LIMIT 1").fetchone()
                is not None
            )
            assert c.execute("SELECT public.postgis_version()").fetchone()[0]
            plan = "\n".join(
                r[0]
                for r in c.execute("EXPLAIN SELECT id FROM public.locations WHERE ST_DWithin(geom, ST_SetSRID(ST_MakePoint(77.5, 34.1), 4326), 1.0)").fetchall()
            )
            assert "locations" in plan

            c.execute("INSERT INTO public.users (username, password_hash, role) VALUES ('u_rls_1', 'h', 'viewer')")
            c.execute("UPDATE public.users SET is_active = false WHERE username = 'u_rls_1'")
            c.execute("INSERT INTO public.audit_log (action, outcome) VALUES ('rls_probe', 'success')")
            c.execute("INSERT INTO public.simulation_runs (params, before, after, explanation) VALUES ('{}','{}','{}','{}')")
            c.execute("UPDATE public.inventory SET stock = stock WHERE location_id = 'Base_01'")
            c.execute(
                "INSERT INTO public.iot_events (device_id, tag_id, event_type, location_id, supply_id, quantity, stock_before, stock_after) "
                "VALUES ('d','t','COUNT','Base_01','Food',1,1,1)"
            )
            c.execute("DELETE FROM public.iot_events")
            c.commit()

            # Denied operations across table privilege tiers
            c.execute("SELECT pg_catalog.set_config('app.actor_role', 'system', true)")
            denied_sql = [
                "INSERT INTO public.locations (id, name, kind, geom) VALUES ('X','X','DEPOT',ST_SetSRID(ST_MakePoint(0,0),4326))",
                "UPDATE public.locations SET name = 'X' WHERE id = 'Base_01'",
                "DELETE FROM public.locations WHERE id = 'Base_01'",
                "INSERT INTO public.depots (location_id, depot_class, storage_capacity_units) VALUES ('Base_01','A',10)",
                "UPDATE public.routes SET nominal_speed_kmh = 99",
                "UPDATE public.vehicles SET available = false",
                "INSERT INTO public.supplies (id, base_daily_demand, weather_sensitivity, criticality_weight) VALUES ('X',1,0.1,0.1)",
                "UPDATE public.terrain SET difficulty = 0.1",
                "INSERT INTO public.weather (day_index, obs_date, severity_index, kind) VALUES (999,'2026-01-01',0.1,'OUTLOOK')",
                "DELETE FROM public.consumption WHERE day_index = 0",
                "UPDATE public.audit_log SET outcome = 'failure'",
                "DELETE FROM public.audit_log",
                "UPDATE public.simulation_runs SET params = '{}'",
                "DELETE FROM public.simulation_runs",
                "DELETE FROM public.users WHERE username = 'u_rls_1'",
                "INSERT INTO public.inventory (location_id, supply_id, stock, initial_stock) VALUES ('Base_01','Food',1,1)",
                "DELETE FROM public.inventory WHERE location_id = 'Base_01'",
                "TRUNCATE public.iot_events",
                "INSERT INTO public.schema_migrations (version, name, checksum) VALUES ('9999','bad','bad')",
            ]
            for sql in denied_sql:
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    c.execute(sql)
                c.rollback()
                c.execute("SELECT pg_catalog.set_config('app.actor_role', 'system', true)")
    finally:
        with psycopg.connect(migrate.dsn_of(hardened_scratch), autocommit=True) as c:
            c.execute(f"DROP OWNED BY {role}")
        with psycopg.connect(_admin_dsn(), autocommit=True) as c:
            c.execute(f"DROP ROLE IF EXISTS {role}")


def test_supabase_api_roles_blocked_when_present_on_cluster(hardened_scratch):
    """Verify anon/authenticated have zero privileges and zero RLS bypasses across all 19 tables, views, sequences, and PostGIS RPC."""
    created: list[str] = []
    try:
        with psycopg.connect(_admin_dsn(), autocommit=True) as c:
            is_super = c.execute("SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = current_user").fetchone()[0]
            for rname in ("anon", "authenticated"):
                if not c.execute("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = %s", (rname,)).fetchone():
                    if not is_super:
                        pytest.skip("needs superuser to temporarily create anon/authenticated roles for verification")
                    c.execute(f"CREATE ROLE {rname} NOLOGIN INHERIT")
                    created.append(rname)

        # Simulate pre-hardening Supabase exposure across public schema, tables (incl. spatial_ref_sys), sequences & st_estimatedextent
        with psycopg.connect(migrate.dsn_of(hardened_scratch), autocommit=True) as c:
            for rname in ("anon", "authenticated"):
                c.execute(f"GRANT USAGE, CREATE ON SCHEMA public TO {rname}")
                c.execute(f"GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO {rname}")
                c.execute(f"GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO {rname}")

        sql_0006 = (MIGRATIONS / "0006_supabase_rls_and_role_hardening.sql").read_text(encoding="utf-8")
        with psycopg.connect(migrate.dsn_of(hardened_scratch), autocommit=False) as c:
            c.execute(sql_0006)
            ver_num = int(c.execute("SHOW server_version_num").fetchone()[0])
            priv_list = "SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER" + (",MAINTAIN" if ver_num >= 170000 else "")
            for rname in ("anon", "authenticated"):
                assert c.execute("SELECT has_schema_privilege(%s, 'public', 'USAGE,CREATE')", (rname,)).fetchone()[0] is False
                assert c.execute("SELECT has_schema_privilege(%s, 'app_internal', 'USAGE,CREATE')", (rname,)).fetchone()[0] is False
                for t in ALL_APP_TABLES + ("v_consumption_enriched", "spatial_ref_sys", "geometry_columns", "geography_columns"):
                    assert (
                        c.execute(
                            "SELECT has_table_privilege(%s, %s, %s)",
                            (rname, f"public.{t}", priv_list),
                        ).fetchone()[0]
                        is False
                    ), f"{rname} still holds privileges on public.{t}"
                for s in ALL_SEQUENCES:
                    assert (
                        c.execute(
                            "SELECT has_sequence_privilege(%s, %s, 'USAGE,SELECT,UPDATE')",
                            (rname, f"public.{s}"),
                        ).fetchone()[0]
                        is False
                    )
                for fn in (
                    "public.st_estimatedextent(text, text)",
                    "public.st_estimatedextent(text, text, text)",
                    "public.st_estimatedextent(text, text, text, boolean)",
                ):
                    if c.execute("SELECT to_regprocedure(%s) IS NOT NULL", (fn,)).fetchone()[0]:
                        assert c.execute("SELECT has_function_privilege(%s, %s, 'EXECUTE')", (rname, fn)).fetchone()[0] is False

            # Direct SET LOCAL ROLE probes on anon and authenticated: SELECT/INSERT/UPDATE/DELETE all fail
            for rname in ("anon", "authenticated"):
                c.execute("SAVEPOINT sp_role")
                c.execute(f"SET LOCAL ROLE {rname}")
                for probe in (
                    "SELECT * FROM public.users",
                    "SELECT * FROM public.audit_log",
                    "SELECT * FROM public.schema_migrations",
                    "SELECT * FROM public.locations",
                    "SELECT * FROM public.spatial_ref_sys LIMIT 1",
                    "SELECT * FROM public.v_consumption_enriched LIMIT 1",
                    "INSERT INTO public.users (username, password_hash, role) VALUES ('pwn','h','admin')",
                    "UPDATE public.inventory SET stock = 0",
                    "DELETE FROM public.routes",
                    "SELECT app_internal.actor_role()",
                ):
                    with pytest.raises(psycopg.errors.InsufficientPrivilege):
                        c.execute("SAVEPOINT sp_probe")
                        c.execute(probe)
                    c.execute("ROLLBACK TO SAVEPOINT sp_probe")
                c.execute("ROLLBACK TO SAVEPOINT sp_role")

                # Defense-in-depth check: even if USAGE + DML were mistakenly granted back, RLS still blocks every row!
                c.execute("SAVEPOINT sp_rls_only")
                c.execute(f"GRANT USAGE ON SCHEMA public TO {rname}")
                c.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.users, public.inventory, public.audit_log TO {rname}")
                c.execute(f"SET LOCAL ROLE {rname}")
                assert c.execute("SELECT count(*) FROM public.users").fetchone()[0] == 0
                assert c.execute("SELECT count(*) FROM public.inventory").fetchone()[0] == 0
                assert c.execute("SELECT count(*) FROM public.audit_log").fetchone()[0] == 0
                assert c.execute("UPDATE public.inventory SET stock = 999 RETURNING location_id").fetchall() == []
                assert c.execute("DELETE FROM public.users RETURNING id").fetchall() == []
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    c.execute("INSERT INTO public.users (username, password_hash, role) VALUES ('rls_blk','h','admin')")
                c.execute("ROLLBACK TO SAVEPOINT sp_rls_only")
            c.commit()
    finally:
        if created:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute(f'DROP DATABASE IF EXISTS "{config.database_name(hardened_scratch)}" WITH (FORCE)')
                for rname in created:
                    c.execute(f"DROP ROLE IF EXISTS {rname}")


@pytest.mark.parametrize("already_applied_0006", [False, True])
def test_0006_spatial_ref_sys_lock_order_prevents_autovacuum_deadlock(db_available, tmp_path, already_applied_0006):
    """Deterministic regression test for the 0006 spatial_ref_sys <-> autovacuum AB-BA deadlock.

    Session A holds ShareUpdateExclusiveLock on public.spatial_ref_sys (the lock held by
    autovacuum VACUUM ANALYZE). Session B runs 0006 in a transaction. Once Session B blocks
    on AccessExclusiveLock for spatial_ref_sys, Session A updates spatial_ref_sys's pg_class
    row (simulated via REVOKE SELECT from an unrelated role). On unfixed 0006, Session B
    already updated pg_class.relacl via REVOKE before ENABLE ROW LEVEL SECURITY, deterministically
    raising DeadlockDetected. With ENABLE ROW LEVEL SECURITY ordered first, both commit cleanly.
    """
    if not db_available:
        pytest.skip("no test database server")
    import shutil
    import threading
    import time

    db_name = "logistics_dl_reg_" + uuid.uuid4().hex[:8]
    peer_role = "plsd_dl_peer_" + uuid.uuid4().hex[:8]
    created_roles: list[str] = []
    url = re.sub(r"/[^/?]+(\?.*)?$", f"/{db_name}", config.DATABASE_URL)
    dsn = migrate.dsn_of(url)

    with _role_snapshot():
        try:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                is_super = c.execute("SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = current_user").fetchone()[0]
                if not is_super:
                    pytest.skip("needs superuser to temporarily create test roles for lock-order verification")
                c.execute(f'CREATE DATABASE "{db_name}"')
                c.execute(f'CREATE ROLE "{peer_role}" NOLOGIN')
                created_roles.append(peer_role)
                for rname in ("anon", "authenticated"):
                    if not c.execute("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = %s", (rname,)).fetchone():
                        c.execute(f"CREATE ROLE {rname} NOLOGIN INHERIT")
                        created_roles.append(rname)

            if already_applied_0006:
                migrate.migrate(url, MIGRATIONS)
            else:
                m_dir = tmp_path / "migrations_0005"
                shutil.copytree(MIGRATIONS, m_dir)
                (m_dir / "0006_supabase_rls_and_role_hardening.sql").unlink()
                migrate.migrate(url, m_dir)

            with psycopg.connect(dsn, autocommit=True) as c:
                if not c.execute("SELECT to_regclass('public.spatial_ref_sys') IS NOT NULL").fetchone()[0]:
                    pytest.skip("public.spatial_ref_sys not present")
                c.execute(f'GRANT SELECT ON TABLE public.spatial_ref_sys TO "{peer_role}"')
                for rname in ("anon", "authenticated"):
                    c.execute(f"GRANT USAGE ON SCHEMA public TO {rname}")
                    c.execute(f"GRANT SELECT ON TABLE public.spatial_ref_sys TO {rname}")

            sql_0006 = (MIGRATIONS / "0006_supabase_rls_and_role_hardening.sql").read_text(encoding="utf-8")
            a_locked = threading.Event()
            b_started = threading.Event()
            errs: dict[str, BaseException] = {}

            def session_b() -> None:
                try:
                    assert a_locked.wait(timeout=10), "Session A failed to acquire ShareUpdateExclusiveLock"
                    with psycopg.connect(dsn, autocommit=False) as cb:
                        cb.execute("SET LOCAL lock_timeout = '10s'")
                        cb.execute("SET LOCAL deadlock_timeout = '100ms'")
                        b_started.set()
                        cb.execute(sql_0006)
                        cb.commit()
                except BaseException as exc:
                    errs["B"] = exc

            def session_a() -> None:
                try:
                    with psycopg.connect(dsn, autocommit=False) as ca:
                        ca.execute("SET LOCAL lock_timeout = '10s'")
                        ca.execute("SET LOCAL deadlock_timeout = '100ms'")
                        ca.execute("LOCK TABLE public.spatial_ref_sys IN SHARE UPDATE EXCLUSIVE MODE")
                        a_locked.set()
                        assert b_started.wait(timeout=10), "Session B failed to start"
                        deadline = time.monotonic() + 8.0
                        while time.monotonic() < deadline:
                            row = ca.execute(
                                "SELECT 1 FROM pg_catalog.pg_locks l "
                                "JOIN pg_catalog.pg_class c ON c.oid = l.relation "
                                "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                                "WHERE n.nspname = 'public' AND c.relname = 'spatial_ref_sys' "
                                "AND l.mode = 'AccessExclusiveLock' AND NOT l.granted"
                            ).fetchone()
                            if row:
                                break
                            time.sleep(0.02)
                        else:
                            raise AssertionError("Session B never blocked on AccessExclusiveLock for public.spatial_ref_sys")
                        ca.execute(f'REVOKE SELECT ON TABLE public.spatial_ref_sys FROM "{peer_role}"')
                        ca.commit()
                except BaseException as exc:
                    errs["A"] = exc

            ta = threading.Thread(target=session_a, daemon=True)
            tb = threading.Thread(target=session_b, daemon=True)
            ta.start()
            tb.start()
            ta.join(timeout=15)
            tb.join(timeout=15)
            assert not ta.is_alive() and not tb.is_alive(), "lock-order regression test timed out"
            assert not errs, f"unexpected deadlock or lock error: {errs!r}"

            # Security postconditions remain intact after 0006 completes under contention.
            with psycopg.connect(dsn, autocommit=True) as c:
                ver_num = int(c.execute("SHOW server_version_num").fetchone()[0])
                priv_list = "SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER" + (",MAINTAIN" if ver_num >= 170000 else "")
                rls_enabled = c.execute(
                    "SELECT c.relrowsecurity FROM pg_catalog.pg_class c "
                    "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'public' AND c.relname = 'spatial_ref_sys'"
                ).fetchone()[0]
                assert rls_enabled is True
                for rname in ("anon", "authenticated"):
                    assert (
                        c.execute(
                            "SELECT has_table_privilege(%s, 'public.spatial_ref_sys', %s)",
                            (rname, priv_list),
                        ).fetchone()[0]
                        is False
                    )
                has_app_roles = bool(c.execute("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname IN ('plsd_app', 'plsd_worker')").fetchone())
                if has_app_roles:
                    pol_exists = bool(
                        c.execute(
                            "SELECT 1 FROM pg_catalog.pg_policies "
                            "WHERE schemaname = 'public' AND tablename = 'spatial_ref_sys' "
                            "AND policyname = 'plsd_spatial_select'"
                        ).fetchone()
                    )
                    assert pol_exists is True
        finally:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
                for rname in created_roles:
                    c.execute(f'DROP ROLE IF EXISTS "{rname}"')


def test_grant_app_privileges_spatial_ref_sys_lock_order_prevents_deadlock(db_available):
    """Regression test: grant_app_privileges() must acquire AccessExclusiveLock on
    spatial_ref_sys via CREATE POLICY before GRANT SELECT updates pg_class.relacl,
    even when the role's spatial_ref_sys policy does not yet exist (DROP POLICY IF EXISTS
    alone does not acquire AccessExclusiveLock when the policy is absent).
    """
    if not db_available:
        pytest.skip("no test database server")
    import threading
    import time

    db_name = "logistics_gap_reg_" + uuid.uuid4().hex[:8]
    peer_role = "plsd_gap_peer_" + uuid.uuid4().hex[:8]
    app_role = "plsd_gap_app_" + uuid.uuid4().hex[:8]
    url = re.sub(r"/[^/?]+(\?.*)?$", f"/{db_name}", config.DATABASE_URL)
    dsn = migrate.dsn_of(url)

    with _role_snapshot():
        try:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                is_super = c.execute("SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = current_user").fetchone()[0]
                if not is_super:
                    pytest.skip("needs superuser to temporarily create test roles for lock-order verification")
                c.execute(f'CREATE DATABASE "{db_name}"')
                c.execute(f'CREATE ROLE "{peer_role}" NOLOGIN')
                c.execute(f'CREATE ROLE "{app_role}" NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS')

            migrate.migrate(url, MIGRATIONS)
            with psycopg.connect(dsn, autocommit=True) as c:
                if not c.execute("SELECT to_regclass('public.spatial_ref_sys') IS NOT NULL").fetchone()[0]:
                    pytest.skip("public.spatial_ref_sys not present")
                c.execute(f'GRANT SELECT ON TABLE public.spatial_ref_sys TO "{peer_role}"')

            a_locked = threading.Event()
            b_started = threading.Event()
            errs: dict[str, BaseException] = {}

            def session_b() -> None:
                try:
                    assert a_locked.wait(timeout=10), "Session A failed to acquire ShareUpdateExclusiveLock"
                    b_started.set()
                    # Call the unwrapped body so _retry_deadlock cannot mask a real deadlock.
                    migrate.grant_app_privileges.__wrapped__(app_role, url)
                except BaseException as exc:
                    errs["B"] = exc

            def session_a() -> None:
                try:
                    with psycopg.connect(dsn, autocommit=False) as ca:
                        ca.execute("SET LOCAL lock_timeout = '10s'")
                        ca.execute("SET LOCAL deadlock_timeout = '100ms'")
                        ca.execute("LOCK TABLE public.spatial_ref_sys IN SHARE UPDATE EXCLUSIVE MODE")
                        a_locked.set()
                        assert b_started.wait(timeout=10), "Session B failed to start"
                        deadline = time.monotonic() + 8.0
                        while time.monotonic() < deadline:
                            row = ca.execute(
                                "SELECT 1 FROM pg_catalog.pg_locks l "
                                "JOIN pg_catalog.pg_class c ON c.oid = l.relation "
                                "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                                "WHERE n.nspname = 'public' AND c.relname = 'spatial_ref_sys' "
                                "AND l.mode = 'AccessExclusiveLock' AND NOT l.granted"
                            ).fetchone()
                            if row:
                                break
                            time.sleep(0.02)
                        else:
                            raise AssertionError("Session B never blocked on AccessExclusiveLock for public.spatial_ref_sys")
                        ca.execute(f'REVOKE SELECT ON TABLE public.spatial_ref_sys FROM "{peer_role}"')
                        ca.commit()
                except BaseException as exc:
                    errs["A"] = exc

            ta = threading.Thread(target=session_a, daemon=True)
            tb = threading.Thread(target=session_b, daemon=True)
            ta.start()
            tb.start()
            ta.join(timeout=15)
            tb.join(timeout=15)
            assert not ta.is_alive() and not tb.is_alive(), "grant_app_privileges lock-order regression test timed out"
            assert not errs, f"unexpected deadlock or lock error: {errs!r}"

            with psycopg.connect(dsn, autocommit=True) as c:
                assert (
                    c.execute(
                        "SELECT has_table_privilege(%s, 'public.spatial_ref_sys', 'SELECT')",
                        (app_role,),
                    ).fetchone()[0]
                    is True
                )
                assert (
                    c.execute(
                        "SELECT 1 FROM pg_catalog.pg_policies WHERE schemaname = 'public' AND tablename = 'spatial_ref_sys' AND policyname = %s",
                        (f"app_{app_role}"[:50] + "_spatial_select",),
                    ).fetchone()
                    is not None
                )
        finally:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
                c.execute(f'DROP ROLE IF EXISTS "{peer_role}"')
                c.execute(f'DROP ROLE IF EXISTS "{app_role}"')


@pytest.mark.parametrize("mode", ["0005", "grant_app_privileges"])
def test_app_table_lock_order_prevents_autovacuum_deadlock(db_available, tmp_path, mode):
    """Deterministic regression test: both 0005 and grant_app_privileges() must acquire
    AccessExclusiveLock on application tables (tested on public.locations) before REVOKE/GRANT
    updates pg_class.relacl, preventing AB-BA deadlocks with concurrent autovacuum.
    """
    if not db_available:
        pytest.skip("no test database server")
    import shutil
    import threading
    import time

    db_name = "logistics_app_dl_" + uuid.uuid4().hex[:8]
    peer_role = "plsd_appdl_peer_" + uuid.uuid4().hex[:8]
    app_role = "plsd_appdl_role_" + uuid.uuid4().hex[:8]
    url = re.sub(r"/[^/?]+(\?.*)?$", f"/{db_name}", config.DATABASE_URL)
    dsn = migrate.dsn_of(url)

    with _role_snapshot():
        try:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                is_super = c.execute("SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = current_user").fetchone()[0]
                if not is_super:
                    pytest.skip("needs superuser to temporarily create test roles for lock-order verification")
                c.execute(f'CREATE DATABASE "{db_name}"')
                c.execute(f'CREATE ROLE "{peer_role}" NOLOGIN')
                c.execute(f'CREATE ROLE "{app_role}" NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS')

            if mode == "0005":
                m_dir = tmp_path / "migrations_0004"
                m_dir.mkdir(parents=True, exist_ok=True)
                for f in sorted(MIGRATIONS.glob("*.sql")):
                    if f.name[:4] <= "0004":
                        shutil.copy2(f, m_dir / f.name)
                migrate.migrate(url, m_dir)
            else:
                migrate.migrate(url, MIGRATIONS)

            with psycopg.connect(dsn, autocommit=True) as c:
                c.execute(f'GRANT SELECT ON TABLE public.locations TO "{peer_role}"')

            sql_0005 = (MIGRATIONS / "0005_production_least_privilege.sql").read_text(encoding="utf-8")
            a_locked = threading.Event()
            b_started = threading.Event()
            errs: dict[str, BaseException] = {}

            def session_b() -> None:
                try:
                    assert a_locked.wait(timeout=10), "Session A failed to acquire ShareUpdateExclusiveLock"
                    if mode == "0005":
                        with psycopg.connect(dsn, autocommit=False) as cb:
                            cb.execute("SET LOCAL lock_timeout = '10s'")
                            cb.execute("SET LOCAL deadlock_timeout = '100ms'")
                            b_started.set()
                            cb.execute(sql_0005)
                            cb.commit()
                    else:
                        b_started.set()
                        # Call unwrapped body so _retry_deadlock cannot mask a real deadlock.
                        migrate.grant_app_privileges.__wrapped__(app_role, url)
                except BaseException as exc:
                    errs["B"] = exc

            def session_a() -> None:
                try:
                    with psycopg.connect(dsn, autocommit=False) as ca:
                        ca.execute("SET LOCAL lock_timeout = '10s'")
                        ca.execute("SET LOCAL deadlock_timeout = '100ms'")
                        ca.execute("LOCK TABLE public.locations IN SHARE UPDATE EXCLUSIVE MODE")
                        a_locked.set()
                        assert b_started.wait(timeout=10), "Session B failed to start"
                        deadline = time.monotonic() + 8.0
                        while time.monotonic() < deadline:
                            row = ca.execute(
                                "SELECT 1 FROM pg_catalog.pg_locks l "
                                "JOIN pg_catalog.pg_class c ON c.oid = l.relation "
                                "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                                "WHERE n.nspname = 'public' AND c.relname = 'locations' "
                                "AND l.mode = 'AccessExclusiveLock' AND NOT l.granted"
                            ).fetchone()
                            if row:
                                break
                            time.sleep(0.02)
                        else:
                            raise AssertionError("Session B never blocked on AccessExclusiveLock for public.locations")
                        ca.execute(f'REVOKE SELECT ON TABLE public.locations FROM "{peer_role}"')
                        ca.commit()
                except BaseException as exc:
                    errs["A"] = exc

            ta = threading.Thread(target=session_a, daemon=True)
            tb = threading.Thread(target=session_b, daemon=True)
            ta.start()
            tb.start()
            ta.join(timeout=15)
            tb.join(timeout=15)
            assert not ta.is_alive() and not tb.is_alive(), f"{mode} lock-order regression test timed out"
            assert not errs, f"unexpected deadlock or lock error in {mode}: {errs!r}"

            with psycopg.connect(dsn, autocommit=True) as c:
                assert (
                    c.execute(
                        "SELECT c.relrowsecurity FROM pg_catalog.pg_class c "
                        "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                        "WHERE n.nspname = 'public' AND c.relname = 'locations'"
                    ).fetchone()[0]
                    is True
                )
                if mode == "grant_app_privileges":
                    assert (
                        c.execute(
                            "SELECT has_table_privilege(%s, 'public.locations', 'SELECT')",
                            (app_role,),
                        ).fetchone()[0]
                        is True
                    )
        finally:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
                c.execute(f'DROP ROLE IF EXISTS "{peer_role}"')
                c.execute(f'DROP ROLE IF EXISTS "{app_role}"')


def test_rls_actor_roles_and_worker_enforce_isolation_and_anti_escalation(hardened_scratch):
    """Test real SQL SELECT/INSERT/UPDATE/DELETE isolation for evaluator, viewer, operator, admin, and plsd_worker (NOBYPASSRLS)."""
    pw_app = "AppPw-" + uuid.uuid4().hex
    pw_wrk = "WrkPw-" + uuid.uuid4().hex
    with psycopg.connect(_admin_dsn(), autocommit=True) as c:
        for r, pw in (("plsd_app", pw_app), ("plsd_worker", pw_wrk)):
            if not c.execute("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = %s", (r,)).fetchone():
                c.execute(f"CREATE ROLE {r} LOGIN PASSWORD '{pw}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS")
            else:
                c.execute(f"ALTER ROLE {r} LOGIN PASSWORD '{pw}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS")

    # Apply 0006 again in case plsd_app/plsd_worker were just created now
    with psycopg.connect(migrate.dsn_of(hardened_scratch), autocommit=True) as c:
        c.execute((MIGRATIONS / "0006_supabase_rls_and_role_hardening.sql").read_text(encoding="utf-8"))
        v_id = c.execute("INSERT INTO public.users (username, password_hash, role) VALUES ('alice_v', 'scrypt$x', 'viewer') RETURNING id").fetchone()[0]
        o_id = c.execute("INSERT INTO public.users (username, password_hash, role) VALUES ('bob_o', 'scrypt$y', 'operator') RETURNING id").fetchone()[0]
        a_id = c.execute("INSERT INTO public.users (username, password_hash, role) VALUES ('carl_a', 'scrypt$z', 'admin') RETURNING id").fetchone()[0]
        c.execute("INSERT INTO public.audit_log (actor, action, outcome) VALUES ('carl_a', 'seed_audit', 'success')")

    app_url = re.sub(r"://[^@]+@", f"://plsd_app:{pw_app}@", migrate.dsn_of(hardened_scratch))
    wrk_url = re.sub(r"://[^@]+@", f"://plsd_worker:{pw_wrk}@", migrate.dsn_of(hardened_scratch))

    def set_ctx(cur, role: str, actor_id: int | None = None, username: str | None = None):
        cur.execute(
            "SELECT pg_catalog.set_config('app.actor_role', %s, true), "
            "pg_catalog.set_config('app.actor_id', %s, true), "
            "pg_catalog.set_config('app.auth_username', %s, true)",
            (role, "" if actor_id is None else str(actor_id), "" if username is None else username),
        )

    with psycopg.connect(app_url, autocommit=False) as c:
        # 1. Evaluator: read scenario only; internal tables hidden; writes denied
        set_ctx(c, "evaluator")
        assert c.execute("SELECT count(*) FROM public.locations").fetchone()[0] == 8
        assert c.execute("SELECT count(*) FROM public.inventory").fetchone()[0] == 80
        assert c.execute("SELECT count(*) FROM public.v_consumption_enriched").fetchone()[0] == 5500
        assert c.execute("SELECT count(*) FROM public.users").fetchone()[0] == 0
        assert c.execute("SELECT count(*) FROM public.audit_log").fetchone()[0] == 0
        assert c.execute("SELECT count(*) FROM public.schema_migrations").fetchone()[0] == 0
        assert c.execute("UPDATE public.inventory SET stock = 0").rowcount == 0
        for bad in (
            "INSERT INTO public.users (username, password_hash, role) VALUES ('ev_adm','h','admin')",
            "INSERT INTO public.iot_events (device_id,tag_id,event_type,location_id,supply_id,quantity,stock_before,stock_after) VALUES ('d','t','COUNT','Base_01','Food',1,1,1)",
            "INSERT INTO public.simulation_runs (params,before,after,explanation) VALUES ('{}','{}','{}','{}')",
            "INSERT INTO public.audit_log (action, outcome) VALUES ('ev','success')",
        ):
            c.execute("SAVEPOINT sp")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute(bad)
            c.execute("ROLLBACK TO SAVEPOINT sp")
        c.rollback()

        # 2. auth_lookup: strictly scoped single-username SELECT; zero enumeration
        set_ctx(c, "auth_lookup", username="alice_v")
        assert c.execute("SELECT username FROM public.users").fetchall() == [("alice_v",)]
        set_ctx(c, "auth_lookup", username="nonexistent")
        assert c.execute("SELECT username FROM public.users").fetchall() == []
        c.rollback()

        # 3. Viewer (`alice_v`): cannot read bob_o, cannot modify bob_o, cannot escalate self to admin, cannot write ops tables
        set_ctx(c, "viewer", actor_id=v_id)
        assert c.execute("SELECT id, username FROM public.users").fetchall() == [(v_id, "alice_v")]
        assert c.execute("SELECT count(*) FROM public.audit_log").fetchone()[0] == 0
        assert c.execute("UPDATE public.users SET token_version = token_version + 1 WHERE id = %s", (o_id,)).rowcount == 0
        # Permitted self password/token_version update without role/active change + non-returning audit INSERT
        c.execute("UPDATE public.users SET token_version = token_version + 1 WHERE id = %s", (v_id,))
        c.execute("INSERT INTO public.audit_log (actor, action, outcome) VALUES ('alice_v', 'viewer_probe', 'success')")
        assert c.execute("UPDATE public.inventory SET stock = 10").rowcount == 0
        assert c.execute("DELETE FROM public.forecasts").rowcount == 0
        for bad in (
            f"UPDATE public.users SET role = 'admin' WHERE id = {v_id}",
            f"UPDATE public.users SET is_active = false WHERE id = {v_id}",
            "INSERT INTO public.users (username, password_hash, role) VALUES ('x_esc','h','admin')",
            "INSERT INTO public.audit_log (actor, action, outcome) VALUES ('alice_v', 'ret_probe', 'success') RETURNING id",
            "INSERT INTO public.simulation_runs (params,before,after,explanation) VALUES ('{}','{}','{}','{}')",
            "INSERT INTO public.forecasts (location_id,supply_id,day_index,forecast_date,kind,value) VALUES ('Base_01','Food',999,'2026-01-01','FORECAST',1)",
            "INSERT INTO public.routes (id,depot_id,destination_id,distance_km,road_condition,nominal_speed_kmh,geom) VALUES ('R9','Depot_A','Base_01',5,0.2,40,ST_GeomFromText('LINESTRING(1 1,2 2)',4326))",
        ):
            c.execute("SAVEPOINT sp")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute(bad)
            c.execute("ROLLBACK TO SAVEPOINT sp")
        c.rollback()

        # 4. Operator (`bob_o`): can update inventory, insert iot_events, insert simulation_runs, update baseline alerts;
        #    CANNOT escalate self, read other users, read audit_log, delete iot_events, or mutate forecasts
        set_ctx(c, "operator", actor_id=o_id)
        assert c.execute("SELECT id FROM public.users").fetchall() == [(o_id,)]
        assert c.execute("SELECT count(*) FROM public.audit_log").fetchone()[0] == 0
        assert c.execute("UPDATE public.inventory SET stock = stock WHERE location_id = 'Base_01'").rowcount > 0
        c.execute(
            "INSERT INTO public.iot_events (device_id,tag_id,event_type,location_id,supply_id,quantity,stock_before,stock_after) "
            "VALUES ('d','t','COUNT','Base_01','Food',1,1,1)"
        )
        c.execute("INSERT INTO public.simulation_runs (params,before,after,explanation) VALUES ('{}','{}','{}','{}')")
        assert c.execute("DELETE FROM public.iot_events").rowcount == 0
        assert c.execute("DELETE FROM public.forecasts").rowcount == 0
        for bad in (
            f"UPDATE public.users SET role = 'admin' WHERE id = {o_id}",
            "INSERT INTO public.forecasts (location_id,supply_id,day_index,forecast_date,kind,value) VALUES ('Base_01','Food',999,'2026-01-01','FORECAST',1)",
        ):
            c.execute("SAVEPOINT sp")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute(bad)
            c.execute("ROLLBACK TO SAVEPOINT sp")
        c.rollback()

        # 5. Admin (`carl_a`): can read all users, create user, read audit_log, delete iot_events, manage forecasts
        set_ctx(c, "admin", actor_id=a_id)
        assert len(c.execute("SELECT id FROM public.users").fetchall()) == 3
        assert c.execute("SELECT count(*) FROM public.audit_log").fetchone()[0] == 1
        c.execute(
            "INSERT INTO public.forecasts (location_id,supply_id,day_index,forecast_date,kind,value) VALUES ('Base_01','Food',999,'2026-01-01','FORECAST',12.5)"
        )
        assert c.execute("DELETE FROM public.forecasts").rowcount > 0
        c.rollback()

    # 6. Dedicated ingestion/worker role `plsd_worker`: zero access to `users`, `audit_log SELECT`, `iot_events DELETE`, `simulation_runs`
    with psycopg.connect(wrk_url, autocommit=False) as w:
        assert w.execute("SELECT count(*) FROM public.locations").fetchone()[0] == 0
        set_ctx(w, "system")
        assert w.execute("SELECT count(*) FROM public.locations").fetchone()[0] == 8
        assert w.execute("SELECT count(*) FROM public.v_consumption_enriched").fetchone()[0] == 5500
        w.execute("UPDATE public.inventory SET stock = stock WHERE location_id = 'Base_01'")
        w.execute(
            "INSERT INTO public.iot_events (device_id,tag_id,event_type,location_id,supply_id,quantity,stock_before,stock_after) "
            "VALUES ('w','t','COUNT','Base_01','Food',1,1,1)"
        )
        w.execute("INSERT INTO public.audit_log (actor, action, outcome) VALUES ('worker', 'iot_ingest', 'success')")
        w.execute("DELETE FROM public.alerts WHERE scenario_key = 'baseline'")
        for denied in (
            "SELECT count(*) FROM public.users",
            "INSERT INTO public.users (username, password_hash, role) VALUES ('w_u','h','admin')",
            "SELECT count(*) FROM public.audit_log",
            "DELETE FROM public.iot_events",
            "SELECT count(*) FROM public.simulation_runs",
            "UPDATE public.routes SET nominal_speed_kmh = 10",
            "DELETE FROM public.depots",
            "DELETE FROM public.vehicles",
            "DELETE FROM public.supplies",
        ):
            w.execute("SAVEPOINT spw")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                w.execute(denied)
            w.execute("ROLLBACK TO SAVEPOINT spw")
        w.commit()


def test_zero_users_bootstrap_and_fastapi_app_on_real_plsd_app_role(db_available, monkeypatch):
    """Verify Supabase-style non-superuser CREATEROLE owner + plsd_app NOBYPASSRLS running real FastAPI Evaluator & RBAC flows."""
    if not db_available:
        pytest.skip("no test database server")
    owner = "sim_owner_" + uuid.uuid4().hex[:6]
    probe_role = "plsd_createrole_probe_" + uuid.uuid4().hex[:6]
    db_name = "logistics_boot_scratch_" + uuid.uuid4().hex[:8]
    pw_owner = "OwnerPw-" + uuid.uuid4().hex
    pw_app = "AppPw-" + uuid.uuid4().hex

    with _role_snapshot() as saved:
        with psycopg.connect(_admin_dsn(), autocommit=True) as c:
            if not c.execute("SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = current_user").fetchone()[0]:
                pytest.skip("needs superuser to create simulated non-superuser CREATEROLE owner")
            c.execute(f"CREATE ROLE {owner} LOGIN PASSWORD '{pw_owner}' NOSUPERUSER CREATEDB CREATEROLE BYPASSRLS")
            c.execute(f'CREATE DATABASE "{db_name}" OWNER {owner}')
            for r, prev in saved.items():
                if prev is not None:
                    c.execute(f"GRANT {r} TO {owner} WITH ADMIN OPTION")
                    if r == "plsd_app":
                        c.execute(f"ALTER ROLE plsd_app LOGIN PASSWORD '{pw_app}'")
            db_super_url = re.sub(r"/[^/?]+(\?.*)?$", f"/{db_name}", _admin_dsn())
            with psycopg.connect(db_super_url, autocommit=True) as db_c:
                db_c.execute("CREATE EXTENSION IF NOT EXISTS postgis")

        owner_url = re.sub(
            r"://[^@]+@([^/]+)/[^/?]+(\?.*)?$",
            rf"://{owner}:{pw_owner}@\1/{db_name}",
            config.DATABASE_URL,
        )
        app_url = re.sub(r"://[^@]+@", f"://plsd_app:{pw_app}@", owner_url)
        try:
            with psycopg.connect(migrate.dsn_of(owner_url), autocommit=True) as c:
                c.execute(f"CREATE ROLE {probe_role} LOGIN PASSWORD '{pw_app}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS")
                assert c.execute(
                    "SELECT admin_option FROM pg_catalog.pg_auth_members m JOIN pg_catalog.pg_roles r ON r.oid = m.roleid "
                    "WHERE r.rolname = %s AND m.member = current_user::regrole",
                    (probe_role,),
                ).fetchone() == (True,)
                c.execute(f"DROP ROLE {probe_role}")
                if not c.execute("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'plsd_app'").fetchone():
                    c.execute(f"CREATE ROLE plsd_app LOGIN PASSWORD '{pw_app}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS")

            assert migrate.migrate(owner_url, MIGRATIONS) == ["0001", "0002", "0003", "0004", "0005", "0006"]
            # Non-superuser owner running grant_app_privileges over extension-owned PostGIS must succeed cleanly without transaction abort
            migrate.grant_app_privileges("plsd_app", owner_url)
            assert migrate.seed_scenario(owner_url) is True

            from sqlalchemy import create_engine, select
            from sqlalchemy.orm import sessionmaker
            from app import auth as auth_mod, bootstrap as boot_mod, database as db_mod, main as main_mod, models as m

            eng = create_engine(app_url, pool_pre_ping=True)
            LocalSess = sessionmaker(bind=eng, expire_on_commit=False)
            monkeypatch.setattr(config, "DATABASE_URL", app_url)
            monkeypatch.setattr(db_mod, "engine", eng)
            monkeypatch.setattr(db_mod, "SessionLocal", LocalSess)
            monkeypatch.setattr(auth_mod, "SessionLocal", LocalSess)
            monkeypatch.setattr(boot_mod, "engine", eng)
            monkeypatch.setattr(
                config,
                "settings",
                config.load(
                    {
                        "APP_ENV": "test",
                        "DATABASE_URL": app_url,
                        "JWT_SECRET": secrets.token_urlsafe(48),
                        "PASSWORD_SCRYPT_LOG_N": "10",
                        "BOOTSTRAP_ADMIN_USERNAME": "sec_boot_admin",
                        "BOOTSTRAP_ADMIN_PASSWORD": "Boot-Admin-Pass-2026!",
                        "AUTO_MIGRATE": "0",
                        "AUTO_SEED_SCENARIO": "0",
                    }
                ),
            )

            def _test_get_db():
                s = LocalSess()
                db_mod.set_db_context(s, role="evaluator")
                try:
                    yield s
                finally:
                    s.close()

            main_mod.app.dependency_overrides[db_mod.get_db] = _test_get_db
            try:
                assert boot_mod.initialise()["admin"] == "created"
                with db_mod.system_session(LocalSess) as db:
                    assert auth_mod.ensure_bootstrap_admin(db) == "users-exist"
                    u = db.scalar(select(m.UserRow).where(m.UserRow.username == "sec_boot_admin"))
                    assert u is not None and u.role == "admin"

                # Exercise live FastAPI endpoints backed strictly by plsd_app (NOBYPASSRLS)
                with TestClient(main_mod.app) as client:
                    # Anonymous read-only visitor
                    assert client.get("/api/dashboard").status_code == 200
                    assert client.get("/api/locations").status_code == 200
                    assert client.get("/api/routes").status_code == 200
                    assert client.get("/api/inventory").status_code == 200
                    assert client.get("/api/forecast").status_code == 200
                    assert client.get("/api/health/detail").status_code == 200
                    assert client.get("/api/users").status_code == 401
                    assert client.get("/api/audit-log").status_code == 401
                    assert (
                        client.post(
                            "/api/iot/update",
                            json={"device_id": "d", "tag_id": "t", "event_type": "COUNT", "location_id": "Base_01", "supply_id": "Food", "quantity": 1},
                        ).status_code
                        == 401
                    )

                    # Spoofed role headers or invalid bearer tokens cannot promote DB RLS context
                    spoof_headers = {"X-Actor-Role": "admin", "X-DB-Role": "system", "Authorization": "Bearer invalid.jwt.token"}
                    assert client.get("/api/users", headers=spoof_headers).status_code == 401
                    assert client.get("/api/audit-log", headers=spoof_headers).status_code == 401
                    hd = client.get("/api/health/detail", headers=spoof_headers)
                    assert hd.status_code == 200 and hd.json()["database"]["schema_version"] is None

                    # Sign in as bootstrapped admin -> verify audit log + create viewer + operator -> verify RBAC & audit trail
                    auth_mod.configure_limiters(2, 60)
                    try:
                        # Failed login + rate-limited login must write audit_log rows cleanly under RLS without errors
                        assert client.post("/api/auth/login", json={"username": "locked_probe", "password": "wrong"}).status_code == 401
                        assert client.post("/api/auth/login", json={"username": "locked_probe", "password": "wrong"}).status_code == 401
                        assert client.post("/api/auth/login", json={"username": "locked_probe", "password": "wrong"}).status_code == 429

                        adm = client.post("/api/auth/login", json={"username": "sec_boot_admin", "password": "Boot-Admin-Pass-2026!"})
                        assert adm.status_code == 200
                        ah = {"Authorization": f"Bearer {adm.json()['access_token']}"}
                        assert client.get("/api/users", headers=ah).status_code == 200
                        assert (
                            client.post(
                                "/api/users", headers=ah, json={"username": "op_live", "password": "Op-Live-Pass-2026!", "role": "operator"}
                            ).status_code
                            == 201
                        )
                        assert (
                            client.post("/api/users", headers=ah, json={"username": "vw_live", "password": "Vw-Live-Pass-2026!", "role": "viewer"}).status_code
                            == 201
                        )

                        vw = client.post("/api/auth/login", json={"username": "vw_live", "password": "Vw-Live-Pass-2026!"})
                        assert vw.status_code == 200
                        vh = {"Authorization": f"Bearer {vw.json()['access_token']}"}
                        assert client.get("/api/auth/me", headers=vh).status_code == 200
                        assert client.get("/api/users", headers=vh).status_code == 403
                        assert client.get("/api/audit-log", headers=vh).status_code == 403
                        assert client.post("/api/simulation/run", headers=vh, json={}).status_code == 403
                        assert (
                            client.post(
                                "/api/auth/change-password", headers=vh, json={"current_password": "Vw-Live-Pass-2026!", "new_password": "Vw-Live-Pass-2026!#2"}
                            ).status_code
                            == 200
                        )

                        op = client.post("/api/auth/login", json={"username": "op_live", "password": "Op-Live-Pass-2026!"})
                        assert op.status_code == 200
                        oh = {"Authorization": f"Bearer {op.json()['access_token']}"}
                        assert client.get("/api/audit-log", headers=oh).status_code == 403
                        assert client.post("/api/simulation/run", headers=oh, json={"demand_increase": 0.1}).status_code == 200
                        assert (
                            client.post(
                                "/api/iot/update",
                                headers=oh,
                                json={
                                    "device_id": "ESP32-1",
                                    "tag_id": "RFID-1",
                                    "event_type": "COUNT",
                                    "location_id": "Base_01",
                                    "supply_id": "Food",
                                    "quantity": 100,
                                },
                            ).status_code
                            == 200
                        )
                        assert client.post("/api/iot/reset", headers=oh).status_code == 403
                        assert client.post("/api/iot/reset", headers=ah).status_code == 200

                        # Verify PostGIS transform query works as plsd_app when spatial_ref_sys is superuser/extension-owned
                        with psycopg.connect(migrate.dsn_of(app_url), autocommit=False) as ac:
                            ac.execute("SELECT pg_catalog.set_config('app.actor_role', 'viewer', true)")
                            assert (
                                ac.execute(
                                    "SELECT ST_X(ST_StartPoint(ST_Transform(geom, 3857))), ST_Length(Geography(geom)) FROM public.routes ORDER BY id LIMIT 1"
                                ).fetchone()
                                is not None
                            )
                            assert ac.execute("SELECT count(*) FROM public.audit_log").fetchone()[0] == 0

                        # Admin reads full audit trail produced under real plsd_app RLS
                        audit_res = client.get("/api/audit-log?limit=100", headers=ah)
                        assert audit_res.status_code == 200
                        entries = {(e["action"], e["outcome"], e.get("actor")) for e in audit_res.json()}
                        assert ("bootstrap_admin_created", "success", None) in entries
                        assert ("login", "failure", "locked_probe") in entries
                        assert ("login", "denied", "locked_probe") in entries
                        assert ("login", "success", "sec_boot_admin") in entries
                        assert ("login", "success", "vw_live") in entries
                        assert ("login", "success", "op_live") in entries
                    finally:
                        auth_mod.configure_limiters(config.settings.login_max_failures, config.settings.login_window_seconds)
            finally:
                main_mod.app.dependency_overrides.pop(db_mod.get_db, None)
                eng.dispose()
        finally:
            monkeypatch.undo()
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
                c.execute(f"DROP ROLE IF EXISTS {probe_role}")
                c.execute(f"DROP ROLE IF EXISTS {owner}")


def test_refusal_audit_rows_persist_under_plsd_app_rls(hardened_scratch, monkeypatch):
    """M-C: verify refusal audit rows persist under restricted plsd_app (NOBYPASSRLS, schema 0006) and fail under evaluator."""
    import concurrent.futures
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app import auth as auth_mod, database as db_mod, main as main_mod

    role = "plsd_mc_" + uuid.uuid4().hex[:8]
    pw = "Pw-" + uuid.uuid4().hex
    with psycopg.connect(_admin_dsn(), autocommit=True) as c:
        c.execute(f"CREATE ROLE {role} LOGIN PASSWORD '{pw}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS")
    migrate.grant_app_privileges(role, hardened_scratch)
    app_url = re.sub(r"//[^@]+@", f"//{role}:{pw}@", hardened_scratch)

    eng = create_engine(app_url, pool_pre_ping=True, pool_size=5, max_overflow=5, pool_timeout=10)
    LocalSess = sessionmaker(bind=eng, expire_on_commit=False)
    monkeypatch.setattr(db_mod, "SessionLocal", LocalSess)
    monkeypatch.setattr(auth_mod, "SessionLocal", LocalSess)
    monkeypatch.setattr(
        config,
        "settings",
        config.load(
            {
                "APP_ENV": "test",
                "DATABASE_URL": app_url,
                "JWT_SECRET": secrets.token_urlsafe(48),
                "PASSWORD_SCRYPT_LOG_N": "10",
                "AUTO_MIGRATE": "0",
                "AUTO_SEED_SCENARIO": "0",
            }
        ),
    )
    auth_mod.configure_limiters(200, 900)

    def _get_db():
        s = LocalSess()
        db_mod.set_db_context(s, role="evaluator")
        try:
            yield s
        finally:
            s.close()

    def _owner_counts():
        with psycopg.connect(migrate.dsn_of(hardened_scratch), autocommit=True) as oc:
            rows = oc.execute("SELECT action, outcome, count(*) FROM public.audit_log GROUP BY action, outcome").fetchall()
        return {(a, o): cnt for a, o, cnt in rows}

    main_mod.app.dependency_overrides[db_mod.get_db] = _get_db
    try:
        with db_mod.system_session(LocalSess) as db:
            auth_mod.create_user(db, "mc_viewer", "Mc-Viewer-Pass-2026!", "viewer")

        # Negative check: inserting into audit_log as evaluator MUST be denied by migration 0006 RLS
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with psycopg.connect(migrate.dsn_of(app_url), autocommit=False) as ec:
                ec.execute("SELECT pg_catalog.set_config('app.actor_role', 'evaluator', true)")
                ec.execute("INSERT INTO public.audit_log (action, outcome) VALUES ('evaluator_probe', 'denied')")

        before = _owner_counts()

        # 14 concurrent failed logins
        def bad_login(i):
            return (
                TestClient(main_mod.app, raise_server_exceptions=False)
                .post("/api/auth/login", json={"username": f"mc_nobody_{i}", "password": "wrong-password-123"})
                .status_code
            )

        with concurrent.futures.ThreadPoolExecutor(max_workers=14) as ex:
            assert list(ex.map(bad_login, range(14))) == [401] * 14

        # 30 forbidden + 20 missing CSRF from signed-in viewer
        vc = TestClient(main_mod.app, raise_server_exceptions=False)
        lr = vc.post("/api/auth/login", json={"username": "mc_viewer", "password": "Mc-Viewer-Pass-2026!"})
        assert lr.status_code == 200
        cookie_val = vc.cookies.get(auth_mod.COOKIE_NAME)

        with concurrent.futures.ThreadPoolExecutor(max_workers=15) as ex:
            assert (
                list(
                    ex.map(
                        lambda _: (
                            TestClient(main_mod.app, raise_server_exceptions=False, cookies={auth_mod.COOKIE_NAME: cookie_val}).get("/api/users").status_code
                        ),
                        range(30),
                    )
                )
                == [403] * 30
            )
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
            assert (
                list(
                    ex.map(
                        lambda _: (
                            TestClient(main_mod.app, raise_server_exceptions=False, cookies={auth_mod.COOKIE_NAME: cookie_val})
                            .post("/api/simulation/run", json={})
                            .status_code
                        ),
                        range(20),
                    )
                )
                == [403] * 20
            )

        # 1 rate-limited login
        auth_mod.configure_limiters(1, 900)
        assert TestClient(main_mod.app).post("/api/auth/login", json={"username": "mc_rl", "password": "bad"}).status_code == 401
        assert TestClient(main_mod.app).post("/api/auth/login", json={"username": "mc_rl", "password": "bad"}).status_code == 429

        after = _owner_counts()
        assert after.get(("login", "failure"), 0) - before.get(("login", "failure"), 0) == 15
        assert after.get(("login", "denied"), 0) - before.get(("login", "denied"), 0) == 1
        assert after.get(("forbidden", "denied"), 0) - before.get(("forbidden", "denied"), 0) == 30
        assert after.get(("csrf_rejected", "denied"), 0) - before.get(("csrf_rejected", "denied"), 0) == 20
    finally:
        auth_mod.configure_limiters(config.settings.login_max_failures, config.settings.login_window_seconds)
        main_mod.app.dependency_overrides.pop(db_mod.get_db, None)
        eng.dispose()
        with psycopg.connect(_admin_dsn(), autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{config.database_name(hardened_scratch)}" WITH (FORCE)')
            c.execute(f"DROP ROLE IF EXISTS {role}")


def test_upgrade_from_0005_and_documented_rollback_in_scratch_db(db_available, tmp_path):
    """Verify CI-only 0005 -> 0006 upgrade and 0006 -> 0005 test rollback in a disposable scratch DB.

    Note: This is NOT the production 0005/0006 -> 0004 rollback artifact; see
    `db/rollback/rollback_0005_0006_safe.sql` and `backend/tests/test_rollback_artifact.py`.
    """
    if not db_available:
        pytest.skip("no test database server")
    db_name = "logistics_updown_scratch_" + uuid.uuid4().hex[:8]
    with _role_snapshot():
        try:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute(f'CREATE DATABASE "{db_name}"')
        except psycopg.Error as e:
            pytest.skip(f"cannot create scratch database: {type(e).__name__}")
        url = re.sub(r"/[^/?]+(\?.*)?$", f"/{db_name}", config.DATABASE_URL)
        try:
            import shutil

            m_dir = tmp_path / "migrations_0005"
            shutil.copytree(MIGRATIONS, m_dir)
            (m_dir / "0006_supabase_rls_and_role_hardening.sql").unlink()
            assert migrate.migrate(url, m_dir) == ["0001", "0002", "0003", "0004", "0005"]
            assert migrate.seed_scenario(url) is True

            # Upgrade from 0005 -> 0006
            assert migrate.migrate(url, MIGRATIONS) == ["0006"]
            assert migrate.current_version(url) == "0006"

            # Documented recovery/rollback back to 0005 baseline state
            with psycopg.connect(migrate.dsn_of(url), autocommit=False) as c:
                for pol, tbl in c.execute(
                    "SELECT policyname, tablename FROM pg_catalog.pg_policies WHERE schemaname = 'public' AND policyname LIKE 'plsd_%'"
                ).fetchall():
                    c.execute(f'DROP POLICY IF EXISTS "{pol}" ON public."{tbl}"')
                if c.execute("SELECT to_regclass('public.spatial_ref_sys') IS NOT NULL").fetchone()[0]:
                    c.execute("ALTER TABLE public.spatial_ref_sys DISABLE ROW LEVEL SECURITY")
                c.execute("DROP SCHEMA IF EXISTS app_internal CASCADE")
                if c.execute("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'plsd_worker'").fetchone():
                    c.execute("REVOKE ALL ON SCHEMA public FROM plsd_worker")
                    for tbl in ALL_APP_TABLES + ("v_consumption_enriched", "spatial_ref_sys"):
                        c.execute(f'REVOKE ALL ON TABLE public."{tbl}" FROM plsd_worker')
                    for s in ALL_SEQUENCES:
                        c.execute(f'REVOKE ALL ON SEQUENCE public."{s}" FROM plsd_worker')
                    c.execute("DROP ROLE plsd_worker")
                c.execute((MIGRATIONS / "0005_production_least_privilege.sql").read_text(encoding="utf-8"))
                c.execute("DELETE FROM public.schema_migrations WHERE version = '0006'")
                c.commit()

            assert migrate.current_version(url) == "0005"
            # Cleanly re-applies 0006 after rollback
            assert migrate.migrate(url, MIGRATIONS) == ["0006"]
            assert migrate.current_version(url) == "0006"
        finally:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
