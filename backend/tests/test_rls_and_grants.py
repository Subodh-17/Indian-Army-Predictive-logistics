"""RLS, privilege-tier, view security_invoker, and role isolation tests for migration 0005."""
from __future__ import annotations

import re
import uuid
from pathlib import Path

import psycopg
import pytest

from app import config, migrate

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"

ALL_APP_TABLES = (
    "alerts", "allocations", "audit_log", "consumption", "depots", "forecasts",
    "inventory", "iot_events", "locations", "priority_scores", "routes",
    "schema_migrations", "simulation_runs", "supplies", "terrain", "users",
    "vehicles", "weather",
)


def _admin_dsn() -> str:
    u = config.DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")
    return re.sub(r"/[^/?]+(\?.*)?$", "/postgres", u)


@pytest.fixture()
def hardened_scratch(db_available):
    if not db_available:
        pytest.skip("no test database server")
    name = "logistics_rls_scratch_" + uuid.uuid4().hex[:8]
    plsd_existed = False
    try:
        with psycopg.connect(_admin_dsn(), autocommit=True) as c:
            plsd_existed = bool(c.execute("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'plsd_app'").fetchone())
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
            if not plsd_existed:
                c.execute("DROP ROLE IF EXISTS plsd_app")


def test_migration_0005_enables_rls_and_security_invoker_view(hardened_scratch):
    with psycopg.connect(migrate.dsn_of(hardened_scratch), autocommit=True) as c:
        rows = c.execute(
            "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity "
            "FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relname = ANY(%s) ORDER BY c.relname",
            (list(ALL_APP_TABLES),),
        ).fetchall()
        assert len(rows) == 18
        assert all(r[1] is True and r[2] is False for r in rows), f"Unexpected RLS flags: {rows}"

        opts = c.execute(
            "SELECT reloptions FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relname = 'v_consumption_enriched'"
        ).fetchone()[0]
        assert opts and "security_invoker=true" in opts


def test_least_privilege_runtime_role_tiers_and_postgis_work(hardened_scratch):
    role = "plsd_rls_" + uuid.uuid4().hex[:8]
    pw = "Pw-" + uuid.uuid4().hex
    with psycopg.connect(_admin_dsn(), autocommit=True) as c:
        c.execute(f"CREATE ROLE {role} LOGIN PASSWORD '{pw}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS")
    migrate.grant_app_privileges(role, hardened_scratch)
    app_url = re.sub(r"//[^@]+@", f"//{role}:{pw}@", hardened_scratch)

    try:
        with psycopg.connect(migrate.dsn_of(app_url), autocommit=True) as c:
            attrs = c.execute(
                "SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole FROM pg_catalog.pg_roles WHERE rolname = %s",
                (role,),
            ).fetchone()
            assert attrs == (False, False, False, False)

            # Allowed reads including security_invoker view and PostGIS geometry operations
            assert c.execute("SELECT count(*) FROM public.locations").fetchone()[0] == 8
            assert c.execute("SELECT count(*) FROM public.v_consumption_enriched").fetchone()[0] == 5500
            assert c.execute("SELECT ST_Y(geom), ST_AsGeoJSON(geom) FROM public.locations WHERE id='Base_01'").fetchone() is not None
            assert c.execute("SELECT public.postgis_version()").fetchone()[0]

            # Allowed writes per tier
            c.execute("INSERT INTO public.users (username, password_hash, role) VALUES ('u_rls_1', 'h', 'viewer')")
            c.execute("UPDATE public.users SET is_active = false WHERE username = 'u_rls_1'")
            c.execute("INSERT INTO public.audit_log (action, outcome) VALUES ('rls_probe', 'success')")
            c.execute("INSERT INTO public.simulation_runs (params, before, after, explanation) VALUES ('{}','{}','{}','{}')")
            c.execute("UPDATE public.inventory SET stock = stock WHERE location_id = 'Base_01'")
            c.execute("INSERT INTO public.iot_events (device_id, tag_id, event_type, location_id, supply_id, quantity, stock_before, stock_after) "
                      "VALUES ('d','t','COUNT','Base_01','Food',1,1,1)")
            c.execute("DELETE FROM public.iot_events")

            # Denied operations across least-privilege boundaries (PostgreSQL raises InsufficientPrivilege / TRUNCATE / DDL blocked)
            denied_sql = [
                "INSERT INTO public.locations (id, name, kind, geom) VALUES ('X','X','DEPOT',ST_SetSRID(ST_MakePoint(0,0),4326))",
                "UPDATE public.locations SET name = 'X' WHERE id = 'Base_01'",
                "DELETE FROM public.locations WHERE id = 'Base_01'",
                "INSERT INTO public.supplies (id, base_daily_demand, weather_sensitivity, criticality_weight) VALUES ('X',1,0.1,0.1)",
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
    finally:
        with psycopg.connect(_admin_dsn(), autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{config.database_name(hardened_scratch)}" WITH (FORCE)')
            c.execute(f"DROP ROLE IF EXISTS {role}")


def test_supabase_api_roles_blocked_when_present_on_cluster(hardened_scratch):
    """When anon/authenticated exist (or created cleanly in an isolated check), verify 0005 denies all access."""
    with psycopg.connect(_admin_dsn(), autocommit=True) as c:
        is_super = c.execute("SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = current_user").fetchone()[0]
        created = []
        for rname in ("anon", "authenticated"):
            if not c.execute("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = %s", (rname,)).fetchone():
                if not is_super:
                    pytest.skip("needs superuser to temporarily create anon/authenticated roles for verification")
                c.execute(f"CREATE ROLE {rname} NOLOGIN INHERIT")
                created.append(rname)

    try:
        # Seed Supabase-like pre-0005 exposure on schema, tables, view and sequences before executing 0005 SQL
        with psycopg.connect(migrate.dsn_of(hardened_scratch), autocommit=True) as c:
            for rname in ("anon", "authenticated"):
                c.execute(f"GRANT USAGE, CREATE ON SCHEMA public TO {rname}")
                c.execute(f"GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO {rname}")
                c.execute(f"GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO {rname}")
                assert c.execute("SELECT has_table_privilege(%s, 'public.users', 'SELECT,DELETE,TRUNCATE')", (rname,)).fetchone()[0] is True

        sql_0005 = (MIGRATIONS / "0005_production_least_privilege.sql").read_text(encoding="utf-8")
        with psycopg.connect(migrate.dsn_of(hardened_scratch), autocommit=True) as c:
            c.execute(sql_0005)
            ver_num = int(c.execute("SHOW server_version_num").fetchone()[0])
            priv_list = "SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER" + (",MAINTAIN" if ver_num >= 170000 else "")
            for rname in ("anon", "authenticated"):
                assert c.execute("SELECT has_schema_privilege(%s, 'public', 'USAGE,CREATE')", (rname,)).fetchone()[0] is False
                for t in ALL_APP_TABLES + ("v_consumption_enriched",):
                    assert c.execute(
                        "SELECT has_table_privilege(%s, %s, %s)",
                        (rname, f"public.{t}", priv_list),
                    ).fetchone()[0] is False
                for s in ("alerts_id_seq", "audit_log_id_seq", "consumption_id_seq", "users_id_seq"):
                    assert c.execute("SELECT has_sequence_privilege(%s, %s, 'USAGE,SELECT,UPDATE')", (rname, f"public.{s}")).fetchone()[0] is False
    finally:
        if created:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute(f'DROP DATABASE IF EXISTS "{config.database_name(hardened_scratch)}" WITH (FORCE)')
                for rname in created:
                    c.execute(f"DROP ROLE IF EXISTS {rname}")


def test_zero_users_bootstrap_and_non_superuser_createrole_path(db_available, monkeypatch):
    """Verify Supabase-style NOSUPERUSER CREATEROLE BYPASSRLS owner + plsd_app NOBYPASSRLS bootstrap on 0 users."""
    if not db_available:
        pytest.skip("no test database server")
    owner = "sim_owner_" + uuid.uuid4().hex[:6]
    probe_role = "plsd_createrole_probe_" + uuid.uuid4().hex[:6]
    db_name = "logistics_boot_scratch_" + uuid.uuid4().hex[:8]
    pw_owner = "OwnerPw-" + uuid.uuid4().hex
    pw_app = "AppPw-" + uuid.uuid4().hex
    plsd_row = None
    with psycopg.connect(_admin_dsn(), autocommit=True) as c:
        if not c.execute("SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = current_user").fetchone()[0]:
            pytest.skip("needs superuser to create simulated non-superuser CREATEROLE owner")
        plsd_row = c.execute("SELECT rolcanlogin FROM pg_catalog.pg_roles WHERE rolname = 'plsd_app'").fetchone()
        c.execute(f"CREATE ROLE {owner} LOGIN PASSWORD '{pw_owner}' NOSUPERUSER CREATEDB CREATEROLE BYPASSRLS")
        c.execute(f'CREATE DATABASE "{db_name}" OWNER {owner}')
        if plsd_row is not None:
            c.execute(f"GRANT plsd_app TO {owner} WITH ADMIN OPTION")
            c.execute(f"ALTER ROLE plsd_app LOGIN PASSWORD '{pw_app}'")
        # Pre-install PostGIS as cluster superuser (matching managed Supabase database provisioning)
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
            # Verify non-superuser owner can provision least-privilege roles with CREATEROLE (ADMIN OPTION)
            c.execute(f"CREATE ROLE {probe_role} LOGIN PASSWORD '{pw_app}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS")
            assert c.execute(
                "SELECT admin_option FROM pg_catalog.pg_auth_members m JOIN pg_catalog.pg_roles r ON r.oid = m.roleid "
                "WHERE r.rolname = %s AND m.member = current_user::regrole",
                (probe_role,),
            ).fetchone() == (True,)
            c.execute(f"DROP ROLE {probe_role}")
            if plsd_row is None:
                c.execute(f"CREATE ROLE plsd_app LOGIN PASSWORD '{pw_app}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS")
        # Run 0001..0005 cleanly as non-superuser CREATEROLE owner (simulating Supabase postgres)
        assert migrate.migrate(owner_url, MIGRATIONS) == ["0001", "0002", "0003", "0004", "0005"]
        assert migrate.seed_scenario(owner_url) is True

        # Switch runtime connection to plsd_app (NOBYPASSRLS) with 0 users and test bootstrap + audit_log
        from sqlalchemy import create_engine, select
        from sqlalchemy.orm import sessionmaker
        from app import auth as auth_mod, models as m

        eng = create_engine(app_url, pool_pre_ping=True)
        LocalSess = sessionmaker(bind=eng, expire_on_commit=False)
        monkeypatch.setattr(config, "DATABASE_URL", app_url)
        monkeypatch.setattr(auth_mod, "SessionLocal", LocalSess)
        import secrets
        monkeypatch.setattr(config, "settings", config.load({
            "APP_ENV": "test",
            "DATABASE_URL": app_url,
            "JWT_SECRET": secrets.token_urlsafe(48),
            "PASSWORD_SCRYPT_LOG_N": "10",
            "BOOTSTRAP_ADMIN_USERNAME": "sec_boot_admin",
            "BOOTSTRAP_ADMIN_PASSWORD": "Boot-Admin-Pass-2026!",
            "AUTO_MIGRATE": "0",
            "AUTO_SEED_SCENARIO": "0",
        }))
        try:
            with LocalSess() as db:
                assert db.scalar(select(m.UserRow)) is None
                assert auth_mod.ensure_bootstrap_admin(db) == "created"
                assert auth_mod.ensure_bootstrap_admin(db) == "users-exist"
                u = db.scalar(select(m.UserRow).where(m.UserRow.username == "sec_boot_admin"))
                assert u is not None and u.role == "admin" and u.password_hash.startswith("scrypt$")
                audit_row = db.scalar(select(m.AuditLogRow).where(m.AuditLogRow.action == "bootstrap_admin_created"))
                assert audit_row is not None and audit_row.outcome == "success"
        finally:
            eng.dispose()
    finally:
        monkeypatch.undo()
        with psycopg.connect(_admin_dsn(), autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
            c.execute(f"DROP ROLE IF EXISTS {probe_role}")
            if plsd_row is None:
                c.execute("DROP ROLE IF EXISTS plsd_app")
            elif not plsd_row[0]:
                c.execute("ALTER ROLE plsd_app NOLOGIN")
            c.execute(f"DROP ROLE IF EXISTS {owner}")
