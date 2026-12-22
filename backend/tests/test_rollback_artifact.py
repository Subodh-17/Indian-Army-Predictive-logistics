"""Tests executing the exact checked-in safe rollback artifact `db/rollback/rollback_0005_0006_safe.sql`.

Covers:
  1. Artifact location, static safety rules, and SHA-256 drift guard.
  2. Hosted-Supabase-like non-superuser owner topology (anon/authenticated/service_role + extension-owned
     spatial_ref_sys): 0004 -> 0005+0006 -> least-privilege plsd_app runtime checks -> rollback -> 0004
     postconditions, zero broad PUBLIC/anon/authenticated privilege restoration, data preservation,
     7ae8532/046ad7a schema compatibility contract, and clean re-apply of 0005+0006.
  3. Superuser CI topology: active plsd_app session termination, extra membership revocation,
     spatial_ref_sys policy/RLS rollback, NOLOGIN enforcement, and data preservation.
  4. Partial migration failure recovery: 0005-only state and partial manual artifacts with 0004 recorded.
  5. Fail-closed preconditions: clean 0004, missing 0004, future version 0007, owned object on plsd_app,
     and SUPERUSER flag on plsd_app (all abort atomically without mutation).
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import uuid
from contextlib import contextmanager
from pathlib import Path

import psycopg
import psycopg.sql
import pytest

from app import config, migrate

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
ROLLBACK_SQL_PATH = ROOT / "db" / "rollback" / "rollback_0005_0006_safe.sql"

# Drift guard: CI fails immediately if rollback SQL diverges from the reviewed checked-in artifact.
EXPECTED_ROLLBACK_LF_SHA256 = "9a278d82a8ea39657c57b0d97731c680fb1d283dabfeffd1c3e0ab0737f4256b"


def _require_db(db_available: bool) -> None:
    if not db_available:
        msg = "PostgreSQL/PostGIS test database not reachable or DATABASE_URL not set"
        if os.getenv("REQUIRE_DB") == "1":
            pytest.fail("REQUIRE_DB=1 but " + msg)
        pytest.skip(msg)


def _handle_setup_error(label: str, exc: psycopg.Error) -> None:
    msg = f"cannot {label}: {type(exc).__name__}"
    if os.getenv("REQUIRE_DB") == "1":
        pytest.fail("REQUIRE_DB=1 and " + msg)
    pytest.skip(msg)

ALL_APP_TABLES = (
    "alerts", "allocations", "audit_log", "consumption", "depots", "forecasts",
    "inventory", "iot_events", "locations", "priority_scores", "routes",
    "schema_migrations", "simulation_runs", "supplies", "terrain", "users",
    "vehicles", "weather",
)

ALL_SEQUENCES = (
    "alerts_id_seq", "allocations_id_seq", "audit_log_id_seq",
    "consumption_id_seq", "forecasts_id_seq", "iot_events_id_seq",
    "priority_scores_id_seq", "simulation_runs_id_seq", "users_id_seq",
)


def _read_rollback_sql() -> str:
    assert ROLLBACK_SQL_PATH.is_file(), f"missing checked-in rollback artifact: {ROLLBACK_SQL_PATH}"
    sql = ROLLBACK_SQL_PATH.read_text(encoding="utf-8")
    actual = hashlib.sha256(sql.encode("utf-8")).hexdigest()
    assert actual == EXPECTED_ROLLBACK_LF_SHA256, (
        f"rollback artifact drifted (got {actual}, expected {EXPECTED_ROLLBACK_LF_SHA256}); "
        "update EXPECTED_ROLLBACK_LF_SHA256 only after reviewing the SQL diff"
    )
    return sql


def _strip_sql_comments(sql: str) -> str:
    return "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))


def _admin_dsn() -> str:
    u = config.DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")
    return re.sub(r"/[^/?]+(\?.*)?$", "/postgres", u)


def _db_url(db_name: str, user: str | None = None, password: str | None = None) -> str:
    base = config.DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")
    if user is not None and password is not None:
        base = re.sub(r"://[^@/]+@", f"://{user}:{password}@", base, count=1)
    return re.sub(r"/[^/?]+(\?.*)?$", f"/{db_name}", base)


def _copy_migrations_up_to(tmp_path: Path, max_version: str, label: str) -> Path:
    dest = tmp_path / f"migrations_{label}_{max_version}"
    dest.mkdir(parents=True, exist_ok=True)
    for f in sorted(MIGRATIONS.glob("*.sql")):
        if f.name[:4] <= max_version:
            shutil.copy2(f, dest / f.name)
    return dest


def _snapshot_app_data(dsn: str) -> dict:
    with psycopg.connect(dsn, autocommit=True) as c:
        counts = {
            t: c.execute(f'SELECT count(*) FROM public."{t}"').fetchone()[0]
            for t in ALL_APP_TABLES
            if t != "schema_migrations"
        }
        migrations = c.execute(
            "SELECT version, name, checksum, applied_at, adopted "
            "FROM public.schema_migrations ORDER BY version"
        ).fetchall()
        users = c.execute(
            "SELECT id, username, password_hash, role, is_active, token_version "
            "FROM public.users ORDER BY id"
        ).fetchall()
        audit = c.execute(
            "SELECT id, actor, action, target, outcome, client_ip, detail "
            "FROM public.audit_log ORDER BY id"
        ).fetchall()
    return {"counts": counts, "migrations": migrations, "users": users, "audit": audit}


def _seed_users_and_audit(dsn: str) -> None:
    with psycopg.connect(dsn, autocommit=False) as c:
        c.execute(
            "INSERT INTO public.users (username, password_hash, role, is_active, token_version) VALUES "
            "('rb_admin', 'scrypt$fake_hash_admin', 'admin', true, 0), "
            "('rb_oper', 'scrypt$fake_hash_oper', 'operator', true, 0), "
            "('rb_view', 'scrypt$fake_hash_view', 'viewer', true, 0)"
        )
        c.execute(
            "INSERT INTO public.audit_log (actor, action, target, outcome, client_ip, detail) VALUES "
            "('rb_admin', 'login', 'rb_admin', 'success', '127.0.0.1', '{\"source\": \"test\"}'::jsonb)"
        )
        c.commit()


def _assert_no_public_or_api_grants(dsn: str, check_api_roles: bool = True) -> None:
    with psycopg.connect(dsn, autocommit=True) as c:
        # PUBLIC must not hold CREATE on schema public.
        pub_create = c.execute(
            "SELECT EXISTS ("
            "  SELECT 1 FROM pg_catalog.pg_namespace n "
            "  CROSS JOIN LATERAL pg_catalog.aclexplode(coalesce(n.nspacl, pg_catalog.acldefault('n', n.nspowner))) acl "
            "  WHERE n.nspname = 'public' AND acl.grantee = 0 AND acl.privilege_type = 'CREATE'"
            ")"
        ).fetchone()[0]
        assert not pub_create, "PUBLIC unexpectedly regained CREATE on schema public"

        # PUBLIC must not hold any ACLs on any app table, view, or sequence.
        pub_acls = c.execute(
            "SELECT c.relname, acl.privilege_type "
            "FROM pg_catalog.pg_class c "
            "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
            "CROSS JOIN LATERAL pg_catalog.aclexplode(c.relacl) acl "
            "WHERE n.nspname = 'public' AND c.relname = ANY(%s) AND acl.grantee = 0",
            (list(ALL_APP_TABLES + ("v_consumption_enriched",) + ALL_SEQUENCES),),
        ).fetchall()
        assert not pub_acls, f"PUBLIC unexpectedly holds ACLs on app objects: {pub_acls}"

        if check_api_roles:
            pg_ver = c.execute("SELECT current_setting('server_version_num')::int").fetchone()[0]
            tbl_privs = (
                "SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER, MAINTAIN"
                if pg_ver >= 170000
                else "SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER"
            )
            for r in ("anon", "authenticated"):
                if not c.execute("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = %s", (r,)).fetchone():
                    continue
                assert not c.execute(
                    "SELECT pg_catalog.has_schema_privilege(%s, 'public', 'USAGE, CREATE')", (r,)
                ).fetchone()[0], f"{r} unexpectedly regained schema public privilege"
                for t in ALL_APP_TABLES + ("v_consumption_enriched",):
                    assert not c.execute(
                        "SELECT pg_catalog.has_table_privilege(%s, %s, %s)",
                        (r, f"public.{t}", tbl_privs),
                    ).fetchone()[0], f"{r} unexpectedly holds privilege on public.{t}"
                for s in ALL_SEQUENCES:
                    assert not c.execute(
                        "SELECT pg_catalog.has_sequence_privilege(%s, %s, 'USAGE, SELECT, UPDATE')",
                        (r, f"public.{s}"),
                    ).fetchone()[0], f"{r} unexpectedly holds privilege on sequence public.{s}"

        # Default ACLs on schema public must grant nothing to PUBLIC, anon, authenticated, plsd_app, or plsd_worker.
        bad_defaults = c.execute(
            "SELECT own.rolname, da.defaclobjtype, coalesce(gr.rolname, 'PUBLIC'), acl.privilege_type "
            "FROM pg_catalog.pg_default_acl da "
            "JOIN pg_catalog.pg_namespace n ON n.oid = da.defaclnamespace "
            "JOIN pg_catalog.pg_roles own ON own.oid = da.defaclrole "
            "CROSS JOIN LATERAL pg_catalog.aclexplode(da.defaclacl) acl "
            "LEFT JOIN pg_catalog.pg_roles gr ON gr.oid = acl.grantee "
            "WHERE own.rolname = current_user AND n.nspname = 'public' "
            "  AND da.defaclobjtype IN ('r', 'S', 'f') "
            "  AND (acl.grantee = 0 OR gr.rolname IN ('anon', 'authenticated', 'plsd_app', 'plsd_worker'))"
        ).fetchall()
        assert not bad_defaults, f"unexpected public default ACL grants remain: {bad_defaults}"


def _assert_runtime_roles_locked(dsn: str, db_name: str) -> None:
    with psycopg.connect(dsn, autocommit=True) as c:
        for r in ("plsd_app", "plsd_worker"):
            row = c.execute(
                "SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls "
                "FROM pg_catalog.pg_roles WHERE rolname = %s",
                (r,),
            ).fetchone()
            if row is None:
                continue
            assert row == (False, False, False, False, False), f"role {r} flags not locked: {row}"

            owned = c.execute(
                "SELECT count(*) FROM pg_catalog.pg_shdepend sh "
                "JOIN pg_catalog.pg_roles gr ON gr.oid = sh.refobjid "
                "WHERE gr.rolname = %s AND sh.deptype = 'o'",
                (r,),
            ).fetchone()[0]
            assert owned == 0, f"role {r} unexpectedly owns {owned} object(s)"

            rel_acls = c.execute(
                "SELECT c.relname, acl.privilege_type "
                "FROM pg_catalog.pg_class c "
                "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                "CROSS JOIN LATERAL pg_catalog.aclexplode(c.relacl) acl "
                "JOIN pg_catalog.pg_roles gr ON gr.oid = acl.grantee "
                "WHERE n.nspname = 'public' AND gr.rolname = %s "
                "  AND c.relname = ANY(%s)",
                (r, list(ALL_APP_TABLES + ("v_consumption_enriched",) + ALL_SEQUENCES)),
            ).fetchall()
            assert not rel_acls, f"role {r} still holds object ACLs: {rel_acls}"

            nsp_acl = c.execute(
                "SELECT acl.privilege_type FROM pg_catalog.pg_namespace n "
                "CROSS JOIN LATERAL pg_catalog.aclexplode(n.nspacl) acl "
                "JOIN pg_catalog.pg_roles gr ON gr.oid = acl.grantee "
                "WHERE n.nspname = 'public' AND gr.rolname = %s",
                (r,),
            ).fetchall()
            assert not nsp_acl, f"role {r} still holds schema public ACLs: {nsp_acl}"

            db_acl = c.execute(
                "SELECT acl.privilege_type FROM pg_catalog.pg_database d "
                "CROSS JOIN LATERAL pg_catalog.aclexplode(d.datacl) acl "
                "JOIN pg_catalog.pg_roles gr ON gr.oid = acl.grantee "
                "WHERE d.datname = %s AND gr.rolname = %s",
                (db_name, r),
            ).fetchall()
            assert not db_acl, f"role {r} still holds direct database ACLs: {db_acl}"

            mems = c.execute(
                "SELECT pr.rolname FROM pg_catalog.pg_auth_members am "
                "JOIN pg_catalog.pg_roles mr ON mr.oid = am.member "
                "JOIN pg_catalog.pg_roles pr ON pr.oid = am.roleid "
                "WHERE mr.rolname = %s",
                (r,),
            ).fetchall()
            assert not mems, f"role {r} still holds memberships: {mems}"


@contextmanager
def _role_snapshot(extra_roles: tuple[str, ...] = ()):
    """Restore cluster-global roles created/altered during disposable rollback tests."""
    tracked = ("plsd_app", "plsd_worker") + extra_roles
    saved: dict[str, tuple[bool, bool, bool, bool, bool] | None] = {}
    with psycopg.connect(_admin_dsn(), autocommit=True) as c:
        for r in tracked:
            row = c.execute(
                "SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls "
                "FROM pg_catalog.pg_roles WHERE rolname = %s",
                (r,),
            ).fetchone()
            saved[r] = tuple(row) if row is not None else None
    try:
        yield saved
    finally:
        with psycopg.connect(_admin_dsn(), autocommit=True) as c:
            for r, prev in saved.items():
                if prev is None:
                    c.execute(f"DROP ROLE IF EXISTS {r}")
                else:
                    if c.execute("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = %s", (r,)).fetchone():
                        flags = " ".join([
                            "LOGIN" if prev[0] else "NOLOGIN",
                            "SUPERUSER" if prev[1] else "NOSUPERUSER",
                            "CREATEDB" if prev[2] else "NOCREATEDB",
                            "CREATEROLE" if prev[3] else "NOCREATEROLE",
                            "BYPASSRLS" if prev[4] else "NOBYPASSRLS",
                        ])
                        c.execute(f"ALTER ROLE {r} {flags}")


def test_rollback_artifact_location_static_safety_and_drift_guard():
    """Verify artifact lives outside db/migrations/, passes safety rules, and matches reviewed SHA-256."""
    assert ROLLBACK_SQL_PATH.parent.name == "rollback"
    assert not list(MIGRATIONS.glob("*rollback*")), "rollback SQL must never be placed in db/migrations/"
    # migrate.discover() must continue accepting all checked-in migrations cleanly.
    versions = [m.version for m in migrate.discover(MIGRATIONS)]
    assert versions == ["0001", "0002", "0003", "0004", "0005", "0006"]

    sql = _read_rollback_sql()
    code = _strip_sql_comments(sql)

    # Transaction & concurrency safety controls
    assert re.search(r"^\s*BEGIN;\s*$", code, re.MULTILINE)
    assert re.search(r"^\s*COMMIT;\s*$", code, re.MULTILINE)
    assert "lock_timeout = '5s'" in code
    assert "statement_timeout = '120s'" in code
    assert f"pg_advisory_xact_lock({migrate.ADVISORY_LOCK_KEY})" in code

    # Strictly forbidden patterns from the unsafe archived rollback
    assert not re.search(r"\bGRANT\b[^;]*\bTO\b[^;]*\b(PUBLIC|anon|authenticated)\b", code, re.IGNORECASE), (
        "rollback must NEVER grant privileges back to PUBLIC, anon, or authenticated"
    )
    assert not re.search(r"\bDROP\s+ROLE\b", code, re.IGNORECASE), (
        "rollback must lock roles with NOLOGIN instead of blind DROP ROLE"
    )
    assert "audit_backup_20261212" not in code.lower(), "rollback must not depend on ad-hoc backup schema"
    assert not re.search(r"security_invoker\s*=\s*false", code, re.IGNORECASE), (
        "rollback must not downgrade v_consumption_enriched back to SECURITY DEFINER"
    )
    code_no_literals = re.sub(r"'(?:''|[^'])*'", "''", code)
    assert not re.search(r"\bTRUNCATE\b|\bDROP\s+TABLE\b", code_no_literals, re.IGNORECASE), (
        "rollback must never truncate or drop application tables"
    )


def test_hosted_like_full_rollback_least_privilege_and_reapply(db_available, tmp_path):
    """Simulate hosted Supabase (non-superuser postgres, supabase_admin PostGIS, anon/authenticated wide grants)."""
    _require_db(db_available)
    rollback_sql = _read_rollback_sql()
    db_name = "logistics_rb_hosted_scratch_" + uuid.uuid4().hex[:8]
    owner = f"sb_pg_{uuid.uuid4().hex[:8]}"
    owner_pw = "SbOwner!" + secrets.token_hex(8)
    sb_admin = f"sb_adm_{uuid.uuid4().hex[:8]}"
    app_pw = "SbApp!" + secrets.token_hex(8)
    api_roles = ("anon", "authenticated", "service_role")

    with _role_snapshot(extra_roles=api_roles):
        try:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                for r in api_roles:
                    if not c.execute("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = %s", (r,)).fetchone():
                        c.execute(psycopg.sql.SQL("CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE").format(psycopg.sql.Identifier(r)))
                c.execute(psycopg.sql.SQL("CREATE ROLE {} NOLOGIN SUPERUSER").format(psycopg.sql.Identifier(sb_admin)))
                c.execute(
                    psycopg.sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER CREATEDB CREATEROLE BYPASSRLS PASSWORD {}").format(
                        psycopg.sql.Identifier(owner), psycopg.sql.Literal(owner_pw)
                    )
                )
                c.execute(psycopg.sql.SQL("CREATE DATABASE {} OWNER {}").format(psycopg.sql.Identifier(db_name), psycopg.sql.Identifier(owner)))
        except psycopg.Error as e:
            _handle_setup_error("create hosted-like scratch environment", e)

        owner_url = _db_url(db_name, owner, owner_pw)
        admin_db_dsn = _db_url(db_name)
        app_dsn = _db_url(db_name, "plsd_app", app_pw)
        m_dir_0004 = _copy_migrations_up_to(tmp_path, "0004", "hosted")
        try:
            # Install PostGIS owned by supabase_admin-like role so owner cannot alter spatial_ref_sys.
            with psycopg.connect(admin_db_dsn, autocommit=True) as c:
                c.execute(f"SET ROLE {sb_admin}")
                c.execute("CREATE EXTENSION IF NOT EXISTS postgis")
                c.execute("RESET ROLE")

            # Apply 0001..0004 as non-superuser owner and seed data.
            assert migrate.migrate(owner_url, m_dir_0004) == ["0001", "0002", "0003", "0004"]
            assert migrate.seed_scenario(owner_url) is True
            _seed_users_and_audit(owner_url)

            # Re-create pre-0005 broad Supabase Data API grants to verify rollback never restores them.
            with psycopg.connect(owner_url, autocommit=True) as c:
                for r in ("anon", "authenticated"):
                    c.execute(f"GRANT USAGE ON SCHEMA public TO {r}")
                    c.execute(f"GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO {r}")
                    c.execute(f"GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO {r}")
                    c.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO {r}")
                    c.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO {r}")

            before = _snapshot_app_data(owner_url)
            assert [r[0] for r in before["migrations"]] == ["0001", "0002", "0003", "0004"]
            assert before["counts"]["locations"] > 0
            assert before["counts"]["users"] == 3
            assert before["counts"]["audit_log"] == 1

            # Forward apply 0005 and 0006 as non-superuser owner (creates plsd_app & plsd_worker itself).
            assert migrate.migrate(owner_url, MIGRATIONS) == ["0005", "0006"]
            assert migrate.current_version(owner_url) == "0006"
            _assert_no_public_or_api_grants(owner_url, check_api_roles=True)

            # Enable LOGIN on plsd_app and exercise real least-privilege runtime access (NOBYPASSRLS).
            with psycopg.connect(owner_url, autocommit=True) as c:
                c.execute(psycopg.sql.SQL("ALTER ROLE plsd_app LOGIN PASSWORD {}").format(psycopg.sql.Literal(app_pw)))
                c.execute(psycopg.sql.SQL("GRANT CONNECT ON DATABASE {} TO plsd_app").format(psycopg.sql.Identifier(db_name)))

            with psycopg.connect(app_dsn, autocommit=False) as ac:
                # Uncontextualized query sees zero rows (default-deny).
                assert ac.execute("SELECT count(*) FROM public.users").fetchone()[0] == 0
                assert ac.execute("SELECT count(*) FROM public.locations").fetchone()[0] == 0
                assert ac.execute("SELECT count(*) FROM public.audit_log").fetchone()[0] == 0

                # Evaluator reads operational data, zero users/audit.
                ac.execute("SELECT pg_catalog.set_config('app.actor_role', 'evaluator', true)")
                assert ac.execute("SELECT count(*) FROM public.locations").fetchone()[0] == before["counts"]["locations"]
                assert ac.execute("SELECT count(*) FROM public.users").fetchone()[0] == 0
                assert ac.execute("SELECT count(*) FROM public.audit_log").fetchone()[0] == 0

                # Viewer sees own user row only, zero audit rows, and RLS blocks iot_events DELETE/INSERT.
                view_id = [u[0] for u in before["users"] if u[1] == "rb_view"][0]
                ac.execute("SELECT pg_catalog.set_config('app.actor_role', 'viewer', true)")
                ac.execute("SELECT pg_catalog.set_config('app.actor_id', %s, true)", (str(view_id),))
                assert ac.execute("SELECT username FROM public.users").fetchall() == [("rb_view",)]
                assert ac.execute("SELECT count(*) FROM public.audit_log").fetchone()[0] == 0
                cur = ac.execute("DELETE FROM public.iot_events")
                assert cur.rowcount == 0
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    with ac.transaction():
                        ac.execute(
                            "INSERT INTO public.iot_events (device_id, tag_id, event_type, location_id, supply_id, "
                            "quantity, stock_before, stock_after, simulated) "
                            "VALUES ('d', 't', 'COUNT', 'Base_01', 'Food', 1, 1, 1, true)"
                        )

                # Operator updates inventory, cannot read audit_log or delete audit_log.
                ac.execute("SELECT pg_catalog.set_config('app.actor_role', 'operator', true)")
                assert ac.execute("SELECT count(*) FROM public.audit_log").fetchone()[0] == 0
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    with ac.transaction():
                        ac.execute("DELETE FROM public.audit_log")

                # Admin reads audit_log and system reads schema_migrations.
                ac.execute("SELECT pg_catalog.set_config('app.actor_role', 'admin', true)")
                assert ac.execute("SELECT count(*) FROM public.audit_log").fetchone()[0] == 1
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    with ac.transaction():
                        ac.execute("TRUNCATE public.alerts")

                ac.execute("SELECT pg_catalog.set_config('app.actor_role', 'system', true)")
                assert ac.execute("SELECT max(version) FROM public.schema_migrations").fetchone()[0] == "0006"
                ac.rollback()

            # Execute exact checked-in rollback artifact as non-superuser owner.
            with psycopg.connect(owner_url, autocommit=True) as c:
                c.execute(rollback_sql)

            # Post-rollback verification: no public/api grants, locked roles, clean schema 0004, exact data intact.
            _assert_no_public_or_api_grants(owner_url, check_api_roles=True)
            _assert_runtime_roles_locked(owner_url, db_name)

            # plsd_app can no longer log in, and non-superuser owner retained ADMIN OPTION on plsd_app.
            with pytest.raises(psycopg.OperationalError):
                with psycopg.connect(app_dsn, autocommit=True) as _:
                    pass
            with psycopg.connect(owner_url, autocommit=True) as c:
                c.execute("ALTER ROLE plsd_app NOLOGIN")

            with psycopg.connect(owner_url, autocommit=True) as c:
                assert c.execute(
                    "SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname = 'app_internal'"
                ).fetchone() is None
                rls_rows = c.execute(
                    "SELECT c.relname, c.relrowsecurity FROM pg_catalog.pg_class c "
                    "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'public' AND c.relname = ANY(%s)",
                    (list(ALL_APP_TABLES),),
                ).fetchall()
                assert len(rls_rows) == 18 and all(r[1] is False for r in rls_rows)
                pols = c.execute(
                    "SELECT policyname, tablename FROM pg_catalog.pg_policies "
                    "WHERE schemaname = 'public' AND tablename = ANY(%s)",
                    (list(ALL_APP_TABLES),),
                ).fetchall()
                assert not pols
                opts = c.execute(
                    "SELECT c.reloptions FROM pg_catalog.pg_class c "
                    "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'public' AND c.relname = 'v_consumption_enriched'"
                ).fetchone()[0]
                assert opts and "security_invoker=true" in opts

            after = _snapshot_app_data(owner_url)
            assert after["migrations"] == before["migrations"]
            assert after["counts"] == before["counts"]
            assert after["users"] == before["users"]
            assert after["audit"] == before["audit"]

            # Compatible backend pairing contract:
            # 046ad7a (expects 0006) refuses 0004; 7ae8532-like (expects 0004) succeeds.
            with pytest.raises(migrate.MigrationError, match="0004.*0006"):
                migrate.verify_schema(owner_url, MIGRATIONS)
            assert migrate.verify_schema(owner_url, m_dir_0004) == "0004"

            # Re-applying 0005 and 0006 after rollback succeeds cleanly.
            assert migrate.migrate(owner_url, MIGRATIONS) == ["0005", "0006"]
            assert migrate.current_version(owner_url) == "0006"
        finally:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
                c.execute(f"DROP ROLE IF EXISTS {owner}")
                c.execute(f"DROP ROLE IF EXISTS {sb_admin}")


def test_superuser_ci_topology_terminates_sessions_and_cleans_memberships(db_available, tmp_path):
    """Verify active plsd_app session termination, extra membership revocation, and spatial_ref_sys rollback."""
    _require_db(db_available)
    rollback_sql = _read_rollback_sql()
    db_name = "logistics_rb_ci_scratch_" + uuid.uuid4().hex[:8]
    app_pw = "CiApp!" + secrets.token_hex(8)
    extra_parent = f"rb_parent_{uuid.uuid4().hex[:8]}"

    with _role_snapshot():
        try:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(db_name)))
                c.execute(psycopg.sql.SQL("CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE").format(psycopg.sql.Identifier(extra_parent)))
        except psycopg.Error as e:
            _handle_setup_error("create scratch database", e)

        url = _db_url(db_name)
        app_dsn = _db_url(db_name, "plsd_app", app_pw)
        m_dir_0004 = _copy_migrations_up_to(tmp_path, "0004", "ci")
        lingering = None
        try:
            assert migrate.migrate(url, m_dir_0004) == ["0001", "0002", "0003", "0004"]
            assert migrate.seed_scenario(url) is True
            _seed_users_and_audit(url)
            before = _snapshot_app_data(url)

            # Create plsd_app/plsd_worker explicitly (0005/0006 skip CREATE ROLE on scratch DBs without API roles).
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute(
                    psycopg.sql.SQL("CREATE ROLE plsd_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD {}").format(
                        psycopg.sql.Literal(app_pw)
                    )
                )
                c.execute("CREATE ROLE plsd_worker NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS")
                c.execute(psycopg.sql.SQL("GRANT {} TO plsd_app").format(psycopg.sql.Identifier(extra_parent)))
                c.execute(psycopg.sql.SQL("GRANT CONNECT ON DATABASE {} TO plsd_app").format(psycopg.sql.Identifier(db_name)))

            assert migrate.migrate(url, MIGRATIONS) == ["0005", "0006"]

            # Open lingering active session as plsd_app before running rollback.
            lingering = psycopg.connect(app_dsn, autocommit=True)
            assert lingering.execute("SELECT 1").fetchone()[0] == 1

            with psycopg.connect(url, autocommit=True) as c:
                c.execute(rollback_sql)

            # Lingering session MUST have been terminated by rollback.
            with pytest.raises(psycopg.OperationalError):
                lingering.execute("SELECT 1")

            _assert_no_public_or_api_grants(url, check_api_roles=False)
            _assert_runtime_roles_locked(url, db_name)

            # Superuser owns spatial_ref_sys, so its policy and RLS are rolled back cleanly.
            with psycopg.connect(url, autocommit=True) as c:
                srs_rls = c.execute(
                    "SELECT relrowsecurity FROM pg_catalog.pg_class c "
                    "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'public' AND c.relname = 'spatial_ref_sys'"
                ).fetchone()[0]
                assert srs_rls is False
                srs_pols = c.execute(
                    "SELECT policyname FROM pg_catalog.pg_policies "
                    "WHERE schemaname = 'public' AND tablename = 'spatial_ref_sys' AND policyname LIKE 'plsd_%'"
                ).fetchall()
                assert not srs_pols

            after = _snapshot_app_data(url)
            assert after["migrations"] == before["migrations"]
            assert after["counts"] == before["counts"]
            assert after["users"] == before["users"]
            assert after["audit"] == before["audit"]
        finally:
            if lingering is not None:
                lingering.close()
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
                c.execute(f"DROP ROLE IF EXISTS {extra_parent}")


def test_partial_migration_0005_only_and_manual_artifact_recovery(db_available, tmp_path):
    """Verify rollback recovers cleanly from (a) 0005-only state and (b) 0004 + partial manual artifacts."""
    _require_db(db_available)
    rollback_sql = _read_rollback_sql()
    db_name = "logistics_rb_partial_scratch_" + uuid.uuid4().hex[:8]

    with _role_snapshot():
        try:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(db_name)))
        except psycopg.Error as e:
            _handle_setup_error("create scratch database", e)

        url = _db_url(db_name)
        m_dir_0004 = _copy_migrations_up_to(tmp_path, "0004", "part4")
        m_dir_0005 = _copy_migrations_up_to(tmp_path, "0005", "part5")
        try:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute("CREATE ROLE plsd_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS")

            # Case A: 0005 applied, 0006 did not commit.
            assert migrate.migrate(url, m_dir_0004) == ["0001", "0002", "0003", "0004"]
            assert migrate.seed_scenario(url) is True
            _seed_users_and_audit(url)
            before = _snapshot_app_data(url)

            assert migrate.migrate(url, m_dir_0005) == ["0005"]
            assert migrate.current_version(url) == "0005"

            with psycopg.connect(url, autocommit=True) as c:
                c.execute(rollback_sql)

            _assert_no_public_or_api_grants(url, check_api_roles=False)
            _assert_runtime_roles_locked(url, db_name)
            assert _snapshot_app_data(url) == before

            # Case B: 0004 recorded, partial manual artifacts left behind (app_internal + plsd_* policy).
            with psycopg.connect(url, autocommit=True) as c:
                c.execute("CREATE SCHEMA app_internal")
                c.execute("ALTER TABLE public.locations ENABLE ROW LEVEL SECURITY")
                c.execute("CREATE POLICY plsd_partial_probe ON public.locations FOR SELECT USING (false)")
                c.execute(rollback_sql)

            with psycopg.connect(url, autocommit=True) as c:
                assert c.execute(
                    "SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname = 'app_internal'"
                ).fetchone() is None
                assert not c.execute(
                    "SELECT policyname FROM pg_catalog.pg_policies "
                    "WHERE schemaname = 'public' AND policyname LIKE 'plsd_%'"
                ).fetchall()
            assert _snapshot_app_data(url) == before

            # Full forward migration succeeds after partial recovery.
            assert migrate.migrate(url, MIGRATIONS) == ["0005", "0006"]
            assert migrate.current_version(url) == "0006"
        finally:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')


def test_precondition_failures_abort_atomically_without_mutation(db_available, tmp_path):
    """Ensure rollback fails closed on invalid preconditions and leaves schema/roles completely unchanged."""
    _require_db(db_available)
    rollback_sql = _read_rollback_sql()
    db_name = "logistics_rb_precond_scratch_" + uuid.uuid4().hex[:8]

    with _role_snapshot():
        try:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(db_name)))
        except psycopg.Error as e:
            _handle_setup_error("create scratch database", e)

        url = _db_url(db_name)
        m_dir_0003 = _copy_migrations_up_to(tmp_path, "0003", "pc3")
        m_dir_0004 = _copy_migrations_up_to(tmp_path, "0004", "pc4")
        try:
            # Subtest A: missing 0004 (only 0001..0003).
            assert migrate.migrate(url, m_dir_0003) == ["0001", "0002", "0003"]
            with psycopg.connect(url, autocommit=True) as c:
                with pytest.raises(psycopg.errors.RaiseException, match="0004 is missing"):
                    c.execute(rollback_sql)
                c.execute("ROLLBACK")

            # Subtest B: clean 0004 with no 0005/0006 artifacts.
            assert migrate.migrate(url, m_dir_0004) == ["0004"]
            with psycopg.connect(url, autocommit=True) as c:
                with pytest.raises(psycopg.errors.RaiseException, match="nothing to roll back"):
                    c.execute(rollback_sql)
                c.execute("ROLLBACK")

            # Advance to full 0006 state with plsd_app role.
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute("CREATE ROLE plsd_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS")
            assert migrate.migrate(url, MIGRATIONS) == ["0005", "0006"]

            # Subtest C: unexpected future version 0007 blocks rollback atomically.
            with psycopg.connect(url, autocommit=True) as c:
                c.execute(
                    "INSERT INTO public.schema_migrations (version, name, checksum) "
                    "VALUES ('0007', 'future_probe', '00')"
                )
                with pytest.raises(psycopg.errors.RaiseException, match="newer than 0006"):
                    c.execute(rollback_sql)
                c.execute("ROLLBACK")
                c.execute("DELETE FROM public.schema_migrations WHERE version = '0007'")
                assert c.execute("SELECT max(version) FROM public.schema_migrations").fetchone()[0] == "0006"

            # Subtest D: object owned by plsd_app blocks rollback before any mutation.
            with psycopg.connect(url, autocommit=True) as c:
                c.execute("CREATE TABLE public._rb_owned_probe (id int)")
                c.execute("ALTER TABLE public._rb_owned_probe OWNER TO plsd_app")
                with pytest.raises(psycopg.errors.RaiseException, match="owns .* database object"):
                    c.execute(rollback_sql)
                c.execute("ROLLBACK")
                # Confirm zero side effects occurred.
                assert c.execute("SELECT max(version) FROM public.schema_migrations").fetchone()[0] == "0006"
                assert c.execute(
                    "SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname = 'app_internal'"
                ).fetchone() is not None
                c.execute("DROP TABLE public._rb_owned_probe")

            # Subtest E: SUPERUSER role flag on plsd_app blocks rollback atomically.
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute("ALTER ROLE plsd_app SUPERUSER")
            with psycopg.connect(url, autocommit=True) as c:
                with pytest.raises(psycopg.errors.RaiseException, match="has SUPERUSER"):
                    c.execute(rollback_sql)
                c.execute("ROLLBACK")
                assert c.execute("SELECT max(version) FROM public.schema_migrations").fetchone()[0] == "0006"
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute("ALTER ROLE plsd_app NOSUPERUSER")

            # Confirm rollback succeeds once preconditions are restored.
            with psycopg.connect(url, autocommit=True) as c:
                c.execute(rollback_sql)
                assert c.execute("SELECT max(version) FROM public.schema_migrations").fetchone()[0] == "0004"
        finally:
            with psycopg.connect(_admin_dsn(), autocommit=True) as c:
                c.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
