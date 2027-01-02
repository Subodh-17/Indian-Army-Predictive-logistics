"""Versioned, repeatable database migrations and guarded scenario seeding.

* Migrations are the numbered ``db/migrations/NNNN_name.sql`` files, applied in order, each inside its own transaction and recorded in
  ``schema_migrations`` together with a SHA-256 of the file. A concurrent runner is excluded with a PostgreSQL advisory lock.
* Re-running is a no-op. If an applied file was edited afterwards the run stops (``MigrationError``) instead of guessing.
* A database created by V5 (tables exist, no ``schema_migrations``) is *adopted*: the baseline is recorded as applied and only the newer
  migrations run. Nothing is dropped, ever. Destructive resets are a separate, explicitly named operation (``reset_database``) that refuses
  to run unless the database name marks it as a development or test database.
* The scenario seed (``db/seed.sql``) is loaded in a single transaction and only into a completely empty scenario; a partially populated
  database is reported, never overwritten.
"""

from __future__ import annotations

import functools
import hashlib
import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path

import psycopg
import psycopg.sql

from . import config

log = logging.getLogger("logistics.migrate")
ADVISORY_LOCK_KEY = 7_262_026_251  # arbitrary constant: "this application's schema lock"
_FILE_RE = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")
DEADLOCK_ATTEMPTS = 5
SCENARIO_TABLES = ("supplies", "locations", "depots", "vehicles", "routes", "terrain", "weather", "consumption", "inventory")
SAFE_RESET_NAME = re.compile(r"(^|[_-])(dev|test|ci|scratch)([_-]|$)", re.I)


class MigrationError(RuntimeError):
    pass


@dataclass(frozen=True)
class MigrationFile:
    version: str
    name: str
    path: Path
    checksum: str
    sql: str


def dsn_of(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://")


def discover(directory: Path) -> list[MigrationFile]:
    if not directory.is_dir():
        raise MigrationError(f"migrations directory not found: {directory}")
    out = []
    for p in sorted(directory.glob("*.sql")):
        m = _FILE_RE.match(p.name)
        if not m:
            raise MigrationError(f"unexpected file name in migrations directory: {p.name} (expected NNNN_name.sql)")
        # Universal-newline decode normalizes CRLF -> LF deterministically so Windows checkouts match Linux/Supabase LF checksums.
        sql = p.read_text(encoding="utf-8")
        out.append(MigrationFile(m.group(1), m.group(2), p, hashlib.sha256(sql.encode("utf-8")).hexdigest(), sql))
    versions = [f.version for f in out]
    if len(set(versions)) != len(versions):
        raise MigrationError("duplicate migration version numbers")
    if not out:
        raise MigrationError(f"no migrations found in {directory}")
    return out


def _table_exists(conn: psycopg.Connection, name: str) -> bool:
    return bool(conn.execute("select to_regclass(%s) is not null", (f"public.{name}",)).fetchone()[0])


def _retry_deadlock(fn):
    """Autovacuum can deadlock with DDL on a freshly loaded table. PostgreSQL rolls the transaction back, so running it again is safe."""

    @functools.wraps(fn)
    def run(*args, **kwargs):
        for attempt in range(1, DEADLOCK_ATTEMPTS + 1):
            try:
                return fn(*args, **kwargs)
            except psycopg.errors.DeadlockDetected:
                if attempt == DEADLOCK_ATTEMPTS:
                    raise
                log.warning("deadlock in %s (attempt %d of %d): retrying", fn.__name__, attempt, DEADLOCK_ATTEMPTS)
                time.sleep(1)

    return run


@_retry_deadlock
def _apply(conn: psycopg.Connection, f: MigrationFile) -> None:
    with conn.transaction():  # all-or-nothing per migration with bounded lock/statement wait
        conn.execute("SET LOCAL lock_timeout = '5s'")
        conn.execute("SET LOCAL statement_timeout = '120s'")
        conn.execute(f.sql)
        conn.execute("insert into schema_migrations (version, name, checksum) values (%s, %s, %s)", (f.version, f.name, f.checksum))


def migrate(url: str | None = None, directory: Path | None = None) -> list[str]:
    """Apply all pending migrations. Returns the versions applied by this call (empty when already up to date)."""
    url = url or migration_url()
    files = discover(directory or config.MIGRATIONS_DIR)
    applied_now: list[str] = []
    with psycopg.connect(dsn_of(url), autocommit=True) as conn:
        conn.execute("select pg_advisory_lock(%s)", (ADVISORY_LOCK_KEY,))
        try:
            conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
                                version text PRIMARY KEY, name text NOT NULL, checksum text NOT NULL,
                                applied_at timestamptz NOT NULL DEFAULT now(), adopted boolean NOT NULL DEFAULT false)""")
            done = {v: c for v, c in conn.execute("select version, checksum from schema_migrations")}
            # a database created by V5 (tables present, nothing recorded): adopt the baseline instead of re-creating it
            if not done and _table_exists(conn, "locations"):
                base = files[0]
                conn.execute(
                    "insert into schema_migrations (version, name, checksum, adopted) values (%s, %s, %s, true)", (base.version, base.name, base.checksum)
                )
                done[base.version] = base.checksum
                log.warning("existing database without migration history: baseline %s adopted without re-running it", base.version)
            for f in files:
                if f.version in done:
                    if done[f.version] != f.checksum:
                        raise MigrationError(
                            f"migration {f.version}_{f.name} was modified after it was applied (checksum mismatch); "
                            "add a new migration instead of editing an applied one"
                        )
                    continue
                _apply(conn, f)
                applied_now.append(f.version)
                log.info("applied migration %s_%s", f.version, f.name)
        finally:
            if not conn.closed:
                try:
                    conn.execute("select pg_advisory_unlock(%s)", (ADVISORY_LOCK_KEY,))
                except psycopg.Error as exc:  # never hide the real migration error behind an unlock failure on a dropped connection (L-4)
                    log.warning("the migration lock was not released (%s)", type(exc).__name__)
    return applied_now


def current_version(url: str | None = None) -> str | None:
    with psycopg.connect(dsn_of(url or config.DATABASE_URL), autocommit=True) as conn:
        if not _table_exists(conn, "schema_migrations"):
            return None
        with conn.transaction():
            conn.execute("SELECT pg_catalog.set_config('app.actor_role', 'system', true)")
            row = conn.execute("select max(version) from schema_migrations").fetchone()
        return row[0] if row else None


def current_version_from_session(db) -> str | None:
    """Read the applied schema version through an existing SQLAlchemy session so runtime probes share the engine login guard (M-1)."""
    from sqlalchemy import text

    if not db.execute(text("select to_regclass('public.schema_migrations') is not null")).scalar():
        return None
    return db.execute(text("select max(version) from schema_migrations")).scalar()


def scenario_state(conn: psycopg.Connection) -> dict[str, int]:
    return {t: conn.execute(psycopg.sql.SQL("select count(*) from {}").format(psycopg.sql.Identifier(t))).fetchone()[0] for t in SCENARIO_TABLES}


def seed_scenario(url: str | None = None, seed_file: Path | None = None) -> bool:
    """Load the illustrative scenario into an EMPTY database. Returns True if it was loaded, False if data already exists.
    A partially populated scenario raises MigrationError: it is never dropped or overwritten."""
    url = url or migration_url()
    seed_file = seed_file or (config.DB_DIR / "seed.sql")
    with psycopg.connect(dsn_of(url), autocommit=True) as conn:
        conn.execute("select pg_advisory_lock(%s)", (ADVISORY_LOCK_KEY,))
        try:
            state = scenario_state(conn)
            filled = {t: n for t, n in state.items() if n}
            if len(filled) == len(SCENARIO_TABLES):
                return False
            if filled:
                raise MigrationError(
                    "scenario tables are partially populated ("
                    + ", ".join(f"{t}={n}" for t, n in filled.items())
                    + "); refusing to seed over them. Restore the data or reset a development database explicitly."
                )
            sql = seed_file.read_text(encoding="utf-8")
            body = re.sub(r"^\s*BEGIN;\s*", "", sql, flags=re.I)
            body = re.sub(r"\s*COMMIT;\s*$", "", body, flags=re.I)
            with conn.transaction():
                conn.execute(body)
            log.info("scenario seed loaded from %s", seed_file.name)
            return True
        finally:
            if not conn.closed:
                try:
                    conn.execute("select pg_advisory_unlock(%s)", (ADVISORY_LOCK_KEY,))
                except psycopg.Error as exc:  # never hide the real error behind an unlock failure on a dropped connection (L-D)
                    log.warning("the migration lock was not released (%s)", type(exc).__name__)


ROLE_RE = re.compile(r"^[a-z_][a-z0-9_]{2,62}$")
WRITABLE_EXCEPT = ("schema_migrations", "spatial_ref_sys", "geometry_columns", "geography_columns")
_READ_ONLY_TABLES = ("schema_migrations", "supplies", "locations", "depots", "vehicles", "routes", "terrain", "weather", "consumption")
_APPEND_ONLY_TABLES = ("audit_log", "simulation_runs")
_CACHE_TABLES = ("iot_events", "forecasts", "alerts", "priority_scores", "allocations")
_WRITE_SEQUENCES = (
    "alerts_id_seq",
    "allocations_id_seq",
    "audit_log_id_seq",
    "forecasts_id_seq",
    "iot_events_id_seq",
    "priority_scores_id_seq",
    "simulation_runs_id_seq",
    "users_id_seq",
)
_ALL_APP_TABLES = _READ_ONLY_TABLES + _APPEND_ONLY_TABLES + ("users", "inventory") + _CACHE_TABLES
_ALL_APP_SEQUENCES = _WRITE_SEQUENCES + ("consumption_id_seq",)


def migration_url() -> str:
    """Connection used for DDL (migrations, seeding, grants): MIGRATION_DATABASE_URL when set, otherwise the application connection."""
    return config.settings.migration_database_url or config.DATABASE_URL


def expected_version(directory: Path | None = None) -> str:
    return discover(directory or config.MIGRATIONS_DIR)[-1].version


# these change only roles, grants and row policies: the code runs without them, but without the protection they add
HARDENING_ONLY_VERSIONS = frozenset({"0005", "0006"})


def check_schema_version(have: str | None, want: str) -> str:
    """Decide whether a database at migration `have` can run a release that ships migrations up to `want`.

    An older (or missing) schema is refused. A *newer* schema is accepted with a warning: migrations are written to stay backward
    compatible with the previous release (expand first, contract in a later release), so the schema can be migrated before the new
    code is deployed, and the code can be rolled back without rolling the schema back. Requiring an exact match made both report
    "not ready".
    """
    if have is None or int(have) < int(want):
        raise MigrationError(
            f"database schema is at version {have or 'none'} but this release needs {want}: run `python -m app.cli migrate` "
            "with a DDL-capable role (MIGRATION_DATABASE_URL) before starting the application"
        )
    if int(have) > int(want):
        log.warning(
            "database schema is at version %s, newer than this release's %s: running on the assumption that the newer "
            "migrations are backward compatible (expected during a migrate-first release or a code rollback)",
            have,
            want,
        )
    return have


def verify_schema(url: str | None = None, directory: Path | None = None) -> str:
    """Read-only check used when AUTO_MIGRATE=0: the database must be at this release's newest migration or later (needs only SELECT)."""
    have, want = current_version(url), expected_version(directory)
    missing = {f.version for f in discover(directory or config.MIGRATIONS_DIR) if have and int(f.version) > int(have)}
    if config.settings.defer_hardening_migrations and missing and missing <= HARDENING_ONLY_VERSIONS:
        log.warning(
            "DEFER_HARDENING_MIGRATIONS=1: running on schema %s without the database hardening of %s (roles, grants, row-level "
            "security). Temporary: apply the migrations and remove this setting",
            have,
            want,
        )
        return have
    return check_schema_version(have, want)


_SCOPED_CLAUSES: dict[tuple[str, str], str] = {
    ("schema_migrations", "SELECT"): "USING ((SELECT app_internal.actor_role()) IN ('viewer', 'operator', 'admin', 'system'))",
    ("users", "SELECT"): (
        "USING ((SELECT app_internal.actor_role()) IN ('admin', 'system') "
        "OR ((SELECT app_internal.actor_role()) IN ('viewer', 'operator', 'token_verify') AND id = (SELECT app_internal.actor_id())) "
        "OR ((SELECT app_internal.actor_role()) = 'auth_lookup' AND username = (SELECT app_internal.auth_username())))"
    ),
    ("users", "INSERT"): "WITH CHECK ((SELECT app_internal.actor_role()) IN ('admin', 'system') AND role IN ('viewer', 'operator', 'admin'))",
    ("users", "UPDATE"): (
        "USING ((SELECT app_internal.actor_role()) IN ('admin', 'system') "
        "OR ((SELECT app_internal.actor_role()) IN ('viewer', 'operator') AND id = (SELECT app_internal.actor_id()))) "
        "WITH CHECK (((SELECT app_internal.actor_role()) IN ('admin', 'system') AND role IN ('viewer', 'operator', 'admin')) "
        "OR ((SELECT app_internal.actor_role()) IN ('viewer', 'operator') AND id = (SELECT app_internal.actor_id()) "
        "AND role = (SELECT app_internal.actor_role()) AND is_active IS TRUE))"
    ),
    ("audit_log", "SELECT"): "USING ((SELECT app_internal.actor_role()) IN ('admin', 'system'))",
    (
        "audit_log",
        "INSERT",
    ): "WITH CHECK ((SELECT app_internal.actor_role()) IN ('admin', 'operator', 'viewer', 'auth_lookup', 'system') AND outcome IN ('success', 'denied', 'failure'))",
    ("inventory", "SELECT"): "USING ((SELECT app_internal.actor_role()) IN ('evaluator', 'viewer', 'operator', 'admin', 'system'))",
    (
        "inventory",
        "UPDATE",
    ): "USING ((SELECT app_internal.actor_role()) IN ('operator', 'admin', 'system')) WITH CHECK ((SELECT app_internal.actor_role()) IN ('operator', 'admin', 'system') AND stock >= 0)",
    ("iot_events", "SELECT"): "USING ((SELECT app_internal.actor_role()) IN ('evaluator', 'viewer', 'operator', 'admin', 'system'))",
    ("iot_events", "INSERT"): "WITH CHECK ((SELECT app_internal.actor_role()) IN ('operator', 'admin', 'system') AND simulated IS TRUE)",
    ("iot_events", "DELETE"): "USING ((SELECT app_internal.actor_role()) IN ('admin', 'system'))",
    ("simulation_runs", "SELECT"): "USING ((SELECT app_internal.actor_role()) IN ('evaluator', 'viewer', 'operator', 'admin', 'system'))",
    (
        "simulation_runs",
        "INSERT",
    ): "WITH CHECK ((SELECT app_internal.actor_role()) IN ('operator', 'admin', 'system') AND pg_catalog.jsonb_typeof(params) = 'object')",
    ("forecasts", "SELECT"): "USING ((SELECT app_internal.actor_role()) IN ('evaluator', 'viewer', 'operator', 'admin', 'system'))",
    ("forecasts", "INSERT"): "WITH CHECK ((SELECT app_internal.actor_role()) IN ('admin', 'system') AND value >= 0)",
    ("forecasts", "DELETE"): "USING ((SELECT app_internal.actor_role()) IN ('admin', 'system'))",
}


def _policy_clause(table: str, cmd: str, has_internal: bool) -> str:
    if not has_internal:
        return "WITH CHECK (true)" if cmd == "INSERT" else ("USING (true) WITH CHECK (true)" if cmd == "UPDATE" else "USING (true)")
    if (table, cmd) in _SCOPED_CLAUSES:
        return _SCOPED_CLAUSES[(table, cmd)]
    if table in ("alerts", "priority_scores", "allocations"):
        if cmd == "SELECT":
            return "USING ((SELECT app_internal.actor_role()) IN ('evaluator', 'viewer', 'operator', 'admin', 'system'))"
        if cmd == "INSERT":
            return "WITH CHECK ((SELECT app_internal.actor_role()) IN ('operator', 'admin', 'system') AND scenario_key = 'baseline')"
        if cmd == "DELETE":
            return "USING ((SELECT app_internal.actor_role()) IN ('operator', 'admin', 'system') AND scenario_key = 'baseline')"
    return "USING ((SELECT app_internal.actor_role()) IN ('evaluator', 'viewer', 'operator', 'admin', 'system'))"


def _ensure_role_policy(
    conn: psycopg.Connection, table: str, policy_prefix: str, cmd: str, role_ident: psycopg.sql.Identifier, *, has_internal: bool = True
) -> None:
    pname = psycopg.sql.Identifier(f"{policy_prefix}_{cmd.lower()}")
    tbl = psycopg.sql.Identifier(table)
    conn.execute(psycopg.sql.SQL("DROP POLICY IF EXISTS {} ON {}").format(pname, tbl))
    clause = _policy_clause(table, cmd, has_internal)
    conn.execute(psycopg.sql.SQL(f"CREATE POLICY {{}} ON {{}} FOR {cmd} TO {{}} {clause}").format(pname, tbl, role_ident))


@_retry_deadlock
def grant_app_privileges(role: str, url: str | None = None) -> None:
    """Give an existing LOGIN role narrowly scoped per-table DML, view SELECT, writable sequences, and matching RLS policies.
    No DDL, no TRUNCATE, no write access to schema_migrations or seeded reference tables, no UPDATE/DELETE on audit_log. Run as owner; idempotent."""
    if not ROLE_RE.match(role):
        raise MigrationError("role name must match ^[a-z_][a-z0-9_]{2,62}$")
    with psycopg.connect(dsn_of(url or migration_url()), autocommit=True) as conn:
        if not conn.execute("select 1 from pg_roles where rolname = %s", (role,)).fetchone():
            raise MigrationError(f"role {role!r} does not exist: create it first (CREATE ROLE {role} LOGIN PASSWORD '...')")
        ident = psycopg.sql.Identifier(role)
        db = conn.execute("select current_database()").fetchone()[0]
        policy_prefix = "plsd_app" if role == "plsd_app" else f"app_{role}"[:50]
        has_internal = bool(conn.execute("select to_regprocedure('app_internal.actor_role()') is not null").fetchone()[0])
        with conn.transaction():
            conn.execute("SET LOCAL lock_timeout = '5s'")
            conn.execute("SET LOCAL statement_timeout = '120s'")
            conn.execute(psycopg.sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(psycopg.sql.Identifier(db), ident))
            conn.execute(psycopg.sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(ident))
            conn.execute(psycopg.sql.SQL("REVOKE CREATE ON SCHEMA public FROM {}").format(ident))
            if has_internal:
                conn.execute(psycopg.sql.SQL("GRANT USAGE ON SCHEMA app_internal TO {}").format(ident))
                conn.execute(psycopg.sql.SQL("GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA app_internal TO {}").format(ident))
            # Acquire AccessExclusiveLock in deterministic order BEFORE any REVOKE/GRANT updates
            # pg_class.relacl to prevent AB-BA deadlocks with autovacuum (DROP POLICY IF EXISTS does
            # not acquire AccessExclusiveLock when a policy is absent) and concurrent grant runs.
            existing_app_tables = [t for t in sorted(_ALL_APP_TABLES) if _table_exists(conn, t)]
            for t in existing_app_tables:
                conn.execute(psycopg.sql.SQL("LOCK TABLE public.{} IN ACCESS EXCLUSIVE MODE").format(psycopg.sql.Identifier(t)))
            for t in existing_app_tables:
                conn.execute(psycopg.sql.SQL("REVOKE ALL PRIVILEGES ON TABLE {} FROM {}").format(psycopg.sql.Identifier(t), ident))
            if _table_exists(conn, "v_consumption_enriched"):
                conn.execute(psycopg.sql.SQL("REVOKE ALL PRIVILEGES ON TABLE v_consumption_enriched FROM {}").format(ident))
                conn.execute(psycopg.sql.SQL("GRANT SELECT ON TABLE v_consumption_enriched TO {}").format(ident))
            for s in _ALL_APP_SEQUENCES:
                if _table_exists(conn, s):
                    conn.execute(psycopg.sql.SQL("REVOKE ALL PRIVILEGES ON SEQUENCE {} FROM {}").format(psycopg.sql.Identifier(s), ident))
            for t in _READ_ONLY_TABLES:
                if _table_exists(conn, t):
                    conn.execute(psycopg.sql.SQL("GRANT SELECT ON TABLE {} TO {}").format(psycopg.sql.Identifier(t), ident))
                    _ensure_role_policy(conn, t, policy_prefix, "SELECT", ident, has_internal=has_internal)
            for t in _APPEND_ONLY_TABLES:
                if _table_exists(conn, t):
                    conn.execute(psycopg.sql.SQL("GRANT SELECT, INSERT ON TABLE {} TO {}").format(psycopg.sql.Identifier(t), ident))
                    _ensure_role_policy(conn, t, policy_prefix, "SELECT", ident, has_internal=has_internal)
                    _ensure_role_policy(conn, t, policy_prefix, "INSERT", ident, has_internal=has_internal)
            if _table_exists(conn, "users"):
                conn.execute(psycopg.sql.SQL("GRANT SELECT, INSERT, UPDATE ON TABLE users TO {}").format(ident))
                for cmd in ("SELECT", "INSERT", "UPDATE"):
                    _ensure_role_policy(conn, "users", policy_prefix, cmd, ident, has_internal=has_internal)
            if _table_exists(conn, "inventory"):
                conn.execute(psycopg.sql.SQL("GRANT SELECT, UPDATE ON TABLE inventory TO {}").format(ident))
                for cmd in ("SELECT", "UPDATE"):
                    _ensure_role_policy(conn, "inventory", policy_prefix, cmd, ident, has_internal=has_internal)
            for t in _CACHE_TABLES:
                if _table_exists(conn, t):
                    conn.execute(psycopg.sql.SQL("GRANT SELECT, INSERT, DELETE ON TABLE {} TO {}").format(psycopg.sql.Identifier(t), ident))
                    for cmd in ("SELECT", "INSERT", "DELETE"):
                        _ensure_role_policy(conn, t, policy_prefix, cmd, ident, has_internal=has_internal)
            if has_internal and _table_exists(conn, "spatial_ref_sys"):
                owns_spatial = bool(
                    conn.execute(
                        "SELECT coalesce(bool_or(r.rolsuper OR pg_catalog.pg_has_role(current_user, c.relowner, 'MEMBER')), false) "
                        "FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                        "CROSS JOIN pg_catalog.pg_roles r "
                        "WHERE n.nspname = 'public' AND c.relname = 'spatial_ref_sys' AND r.rolname = current_user"
                    ).fetchone()[0]
                )
                if owns_spatial:
                    # Acquire AccessExclusiveLock via CREATE POLICY before GRANT updates pg_class.relacl:
                    # DROP POLICY IF EXISTS does not take AccessExclusiveLock when the policy is absent.
                    sp_pol = psycopg.sql.Identifier(f"{policy_prefix}_spatial_select")
                    conn.execute(psycopg.sql.SQL("DROP POLICY IF EXISTS {} ON public.spatial_ref_sys").format(sp_pol))
                    conn.execute(
                        psycopg.sql.SQL(
                            "CREATE POLICY {} ON public.spatial_ref_sys FOR SELECT TO {} USING ((SELECT app_internal.actor_role()) IN ('evaluator', 'viewer', 'operator', 'admin', 'system', 'token_verify', 'auth_lookup'))"
                        ).format(sp_pol, ident)
                    )
                    conn.execute(psycopg.sql.SQL("GRANT SELECT ON TABLE spatial_ref_sys TO {}").format(ident))
                else:
                    log.info("skipping spatial_ref_sys grant/policy: extension table is not owned by current role")
            for s in _WRITE_SEQUENCES:
                if _table_exists(conn, s):
                    conn.execute(psycopg.sql.SQL("GRANT USAGE, SELECT ON SEQUENCE {} TO {}").format(psycopg.sql.Identifier(s), ident))
        log.info("least-privilege grants applied to role %s", role)


def reset_database(url: str | None = None, *, confirm_database_name: str) -> None:
    """DESTRUCTIVE: drop every application table. Only for development/test databases whose *name* says so, only outside production,
    and only when the caller types the database name again."""
    url = url or migration_url()
    name = config.database_name(url)
    if config.settings.is_production:
        raise MigrationError("refusing to reset a database when APP_ENV=production")
    if not SAFE_RESET_NAME.search(name):
        raise MigrationError(f"refusing to reset database {name!r}: its name must contain dev, test, ci or scratch (e.g. logistics_dev)")
    if confirm_database_name != name:
        raise MigrationError(f"confirmation does not match the target database name ({name!r})")
    with psycopg.connect(dsn_of(url), autocommit=True) as conn:
        conn.execute("select pg_advisory_lock(%s)", (ADVISORY_LOCK_KEY,))
        try:
            with conn.transaction():
                conn.execute("DROP VIEW IF EXISTS v_consumption_enriched")
                conn.execute(
                    "DROP TABLE IF EXISTS audit_log, users, simulation_runs, iot_events, allocations, priority_scores, alerts, forecasts, "
                    "consumption, inventory, weather, terrain, routes, vehicles, depots, locations, supplies, schema_migrations CASCADE"
                )
                conn.execute("DROP SCHEMA IF EXISTS app_internal CASCADE")
                conn.execute("DROP SCHEMA IF EXISTS app_internal CASCADE")
        finally:
            if not conn.closed:
                try:
                    conn.execute("select pg_advisory_unlock(%s)", (ADVISORY_LOCK_KEY,))
                except psycopg.Error as exc:  # never hide the real error behind an unlock failure on a dropped connection (L-D)
                    log.warning("the migration lock was not released (%s)", type(exc).__name__)
    log.warning("database %s reset", name)
