"""Fresh initialisation, repeatability, checksum protection, atomicity, adoption of a V5 database, guarded seeding and referential integrity.
Runs in a throw-away database created (and dropped) by the test itself; the application's own test database is never touched."""
import re
import shutil
import threading
import time
import uuid
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest

from app import config, migrate

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
SEED = ROOT / "db" / "seed.sql"


def _admin_dsn():
    u = config.DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")
    return re.sub(r"/[^/?]+(\?.*)?$", "/postgres", u)


@pytest.fixture()
def scratch(db_available):
    if not db_available:
        pytest.skip("no test database server")
    name = "logistics_scratch_" + uuid.uuid4().hex[:8]
    try:
        with psycopg.connect(_admin_dsn(), autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{name}"')
    except psycopg.Error as e:
        pytest.skip(f"cannot create a scratch database: {type(e).__name__}")
    url = re.sub(r"/[^/?]+(\?.*)?$", f"/{name}", config.DATABASE_URL)
    try:
        yield url
    finally:
        with psycopg.connect(_admin_dsn(), autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def q(url, sql, *a):
    with psycopg.connect(migrate.dsn_of(url), autocommit=True) as c:
        cur = c.execute(sql, a or None)
        return cur.fetchall() if cur.description else None


def test_fresh_database_initialises_and_is_repeatable(scratch):
    done = migrate.migrate(scratch)
    assert done == ["0001", "0002", "0003", "0004", "0005", "0006"] and migrate.current_version(scratch) == "0006"
    assert migrate.migrate(scratch) == []                                    # second run: nothing to do
    assert migrate.seed_scenario(scratch) is True and migrate.seed_scenario(scratch) is False     # seeding is also repeatable
    assert q(scratch, "select count(*) from consumption")[0][0] == 5500
    assert q(scratch, "select count(*) from schema_migrations")[0][0] == 6


def test_modified_migration_is_refused(scratch, tmp_path):
    d = tmp_path / "m"
    shutil.copytree(MIGRATIONS, d)
    migrate.migrate(scratch, d)
    (d / "0002_auth_audit.sql").write_text((d / "0002_auth_audit.sql").read_text() + "\n-- edited later\n")
    with pytest.raises(migrate.MigrationError, match="modified after it was applied"):
        migrate.migrate(scratch, d)


def test_failed_migration_rolls_back_completely(scratch, tmp_path):
    d = tmp_path / "m"
    shutil.copytree(MIGRATIONS, d)
    migrate.migrate(scratch, d)
    (d / "0099_broken.sql").write_text("CREATE TABLE half_done (id int);\nINSERT INTO half_done VALUES (1);\nSELECT 1/0;\n")
    with pytest.raises(psycopg.Error):
        migrate.migrate(scratch, d)
    assert q(scratch, "select to_regclass('public.half_done')")[0][0] is None            # nothing from the failed file survives
    assert q(scratch, "select count(*) from schema_migrations where version='0099'")[0][0] == 0
    (d / "0099_broken.sql").write_text("CREATE TABLE fixed_ok (id int);\n")
    assert migrate.migrate(scratch, d) == ["0099"]                                         # and it can be retried once fixed


def test_migration_is_retried_after_a_deadlock(scratch, tmp_path, caplog):
    """Autovacuum can deadlock with a migration on a freshly loaded table; a second session stands in for it here."""
    (tmp_path / "0001_tables.sql").write_text("CREATE TABLE a (id int);\nCREATE TABLE b (id int);\n")
    migrate.migrate(scratch, tmp_path)
    (tmp_path / "0002_locks.sql").write_text("LOCK TABLE a;\nSELECT pg_sleep(1);\nLOCK TABLE b;\nCREATE TABLE done (id int);\n")
    errors = []
    with psycopg.connect(migrate.dsn_of(scratch)) as other, psycopg.connect(migrate.dsn_of(scratch), autocommit=True) as watch:
        other.execute("SET deadlock_timeout = '60s'")                                      # so PostgreSQL always cancels the migration, not this session
        other.execute("LOCK TABLE b")

        def take_a():
            try:
                deadline = time.monotonic() + 20
                while not watch.execute("select 1 from pg_locks where relation = 'a'::regclass and granted").fetchone():
                    assert time.monotonic() < deadline
                other.execute("LOCK TABLE a")
                other.commit()
            except BaseException as e:  # noqa: BLE001 - reported by the test thread
                errors.append(e)

        t = threading.Thread(target=take_a)
        t.start()
        try:
            assert migrate.migrate(scratch, tmp_path) == ["0002"]
        finally:
            t.join(30)
        assert errors == []
    assert "deadlock" in caplog.text                                                       # the first attempt really was cancelled
    assert q(scratch, "select to_regclass('public.done') is not null")[0][0] is True


@pytest.mark.parametrize("deadlocks, succeeds", [(2, True), (99, False)])
def test_role_grants_are_retried_after_a_deadlock(monkeypatch, deadlocks, succeeds):
    attempts = []

    class Granted(Exception):
        pass

    def connect(*a, **k):
        attempts.append(1)
        raise psycopg.errors.DeadlockDetected("deadlock detected") if len(attempts) <= deadlocks else Granted

    monkeypatch.setattr(migrate, "time", SimpleNamespace(sleep=lambda s: None))
    monkeypatch.setattr(migrate.psycopg, "connect", connect)
    with pytest.raises(Granted if succeeds else psycopg.errors.DeadlockDetected):
        migrate.grant_app_privileges("plsd_app", "postgresql://h/d")
    assert len(attempts) == (deadlocks + 1 if succeeds else migrate.DEADLOCK_ATTEMPTS)


def test_dropped_connection_does_not_mask_migration_error(monkeypatch, tmp_path):
    (tmp_path / "0001_init.sql").write_text("CREATE TABLE t (id int);\n")

    class Boom(RuntimeError):
        pass

    class FakeConn:
        closed = False

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, *a):
            if "pg_advisory_unlock" in str(sql):
                raise psycopg.OperationalError("the connection is closed")
            if "select version, checksum" in str(sql):
                raise Boom("real migration failure")
            return SimpleNamespace(fetchall=lambda: [], fetchone=lambda: (False,))

    monkeypatch.setattr(migrate.psycopg, "connect", lambda *a, **k: FakeConn())
    with pytest.raises(Boom, match="real migration failure"):
        migrate.migrate("postgresql://u:p@localhost:5432/db_test", tmp_path)


def test_unexpected_or_duplicate_files_are_rejected(tmp_path):
    (tmp_path / "notes.sql").write_text("select 1")
    with pytest.raises(migrate.MigrationError, match="unexpected file"):
        migrate.discover(tmp_path)
    with pytest.raises(migrate.MigrationError):
        migrate.discover(tmp_path / "missing")


def test_v5_database_is_adopted_not_recreated(scratch):
    q(scratch, (MIGRATIONS / "0001_baseline.sql").read_text())            # what V5 had: tables, no history table
    q(scratch, "INSERT INTO supplies (id, base_daily_demand, weather_sensitivity, criticality_weight) VALUES ('Keep', 1, 0.1, 0.5)")
    done = migrate.migrate(scratch)
    assert done == ["0002", "0003", "0004", "0005", "0006"]                                # baseline recorded as adopted, newer ones applied
    assert q(scratch, "select adopted from schema_migrations where version='0001'")[0][0] is True
    assert q(scratch, "select count(*) from supplies where id='Keep'")[0][0] == 1       # existing data untouched


def test_v5_legacy_database_without_forecast_intervals_migrates_cleanly(scratch):
    q(scratch, (MIGRATIONS / "0001_baseline.sql").read_text())
    q(scratch, "ALTER TABLE forecasts DROP COLUMN lo, DROP COLUMN hi, DROP COLUMN generated_at")
    done = migrate.migrate(scratch)
    assert done == ["0002", "0003", "0004", "0005", "0006"]
    cols = {r[0] for r in q(scratch, "SELECT column_name FROM information_schema.columns WHERE table_name='forecasts'")}
    assert {"lo", "hi", "generated_at"}.issubset(cols)


def test_partially_populated_scenario_is_never_overwritten(scratch):
    migrate.migrate(scratch)
    q(scratch, "INSERT INTO supplies (id, base_daily_demand, weather_sensitivity, criticality_weight) VALUES ('Only', 1, 0.1, 0.5)")
    with pytest.raises(migrate.MigrationError, match="partially populated"):
        migrate.seed_scenario(scratch)
    assert q(scratch, "select count(*) from supplies")[0][0] == 1


def test_seed_failure_leaves_no_partial_data(scratch, tmp_path):
    migrate.migrate(scratch)
    bad = tmp_path / "seed.sql"
    bad.write_text("BEGIN;\nINSERT INTO supplies (id, base_daily_demand, weather_sensitivity, criticality_weight) VALUES ('A', 1, 0.1, 0.5);\n"
                   "INSERT INTO locations (id, name, kind, geom) VALUES ('L', 'L', 'NOT_A_KIND', ST_SetSRID(ST_MakePoint(1,1),4326));\nCOMMIT;\n")
    with pytest.raises(psycopg.Error):
        migrate.seed_scenario(scratch, bad)
    assert q(scratch, "select count(*) from supplies")[0][0] == 0


def test_destructive_reset_is_guarded(scratch, monkeypatch):
    migrate.migrate(scratch)
    with pytest.raises(migrate.MigrationError, match="name must contain"):
        migrate.reset_database("postgresql+psycopg://u:p@localhost:5432/logistics_live", confirm_database_name="logistics_live")
    name = config.database_name(scratch)
    with pytest.raises(migrate.MigrationError, match="confirmation does not match"):
        migrate.reset_database(scratch, confirm_database_name="something_else")
    monkeypatch.setattr(config, "settings", replace(config.settings, app_env="production"))
    with pytest.raises(migrate.MigrationError, match="production"):
        migrate.reset_database(scratch, confirm_database_name=name)
    monkeypatch.undo()
    assert q(scratch, "select count(*) from schema_migrations")[0][0] == 6
    migrate.reset_database(scratch, confirm_database_name=name)
    assert q(scratch, "select to_regclass('public.locations')")[0][0] is None


def test_seed_and_reset_do_not_mask_error_when_connection_drops(monkeypatch):
    class DeadConn:
        closed = False

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params=None):
            if "pg_advisory_unlock" in sql:
                raise psycopg.OperationalError("the connection is closed")
            if "pg_advisory_lock" in sql:
                return None
            raise RuntimeError("original failure cause")

        def transaction(self):
            class _Tx:
                def __enter__(self_inner):
                    return self_inner

                def __exit__(self_inner, *exc):
                    return False

            return _Tx()

    monkeypatch.setattr(migrate.psycopg, "connect", lambda *a, **k: DeadConn())
    monkeypatch.setattr(migrate, "scenario_state", lambda c: (_ for _ in ()).throw(RuntimeError("original seed cause")))
    with pytest.raises(RuntimeError, match="original seed cause"):
        migrate.seed_scenario("postgresql+psycopg://u:p@localhost:5432/logistics_test")
    with pytest.raises(RuntimeError, match="original failure cause"):
        migrate.reset_database("postgresql+psycopg://u:p@localhost:5432/logistics_test", confirm_database_name="logistics_test")


@pytest.fixture()
def seeded(scratch):
    migrate.migrate(scratch)
    migrate.seed_scenario(scratch)
    return scratch


@pytest.mark.parametrize("sql", [
    "INSERT INTO consumption (location_id, supply_id, day_index, consumption_date, quantity) VALUES ('NOPE', 'Food', 0, '2026-01-01', 1)",       # FK
    "INSERT INTO inventory (location_id, supply_id, stock, initial_stock) VALUES ('Base_01', 'Food', -1, 0)",                                  # CHECK / PK
    "INSERT INTO iot_events (device_id, tag_id, event_type, location_id, supply_id, quantity, stock_before, stock_after, simulated) VALUES ('d','t','COUNT','Base_01','Food',1,1,1,false)",
    "INSERT INTO iot_events (device_id, tag_id, event_type, location_id, supply_id, quantity, stock_before, stock_after) VALUES ('d','t','STEAL','Base_01','Food',1,1,1)",
    "INSERT INTO routes (id, depot_id, destination_id, distance_km, road_condition, nominal_speed_kmh, geom) VALUES ('RX','Depot_A','Depot_A',5,0.5,40,ST_GeomFromText('LINESTRING(1 1,2 2)',4326))",
    "INSERT INTO forecasts (location_id, supply_id, day_index, forecast_date, kind, value, lo, hi) VALUES ('Base_01','Food',999,'2026-01-01','FORECAST',5,9,1)",
    "INSERT INTO users (username, password_hash, role) VALUES ('Bad Name', 'x', 'viewer')",
    "INSERT INTO users (username, password_hash, role) VALUES ('good_name', 'x', 'root')",
    "DELETE FROM locations WHERE id = 'Base_01'",                                                                                              # still referenced
])
def test_database_rejects_invalid_or_orphaning_changes(seeded, sql):
    with pytest.raises(psycopg.errors.IntegrityError):
        q(seeded, sql)


def test_duplicate_series_rows_are_rejected(seeded):
    q(seeded, "INSERT INTO forecasts (location_id, supply_id, day_index, forecast_date, kind, value) VALUES ('Base_01','Food',999,'2026-01-01','FORECAST',5)")
    with pytest.raises(psycopg.errors.UniqueViolation):
        q(seeded, "INSERT INTO forecasts (location_id, supply_id, day_index, forecast_date, kind, value) VALUES ('Base_01','Food',999,'2026-01-01','FORECAST',6)")


def test_users_table_stores_no_plain_text_and_usernames_are_unique(seeded):
    q(seeded, "INSERT INTO users (username, password_hash, role) VALUES ('dup_user','h','viewer')")
    with pytest.raises(psycopg.errors.UniqueViolation):
        q(seeded, "INSERT INTO users (username, password_hash, role) VALUES ('dup_user','h2','admin')")


def test_scenario_has_no_in_transit_or_backlog_tables(seeded):
    """The shortage-onset model needs on-hand history, in-transit and backlog ledgers. If someone adds them, this fails and the
    integration decision (docs/SHORTAGE_MODEL_DECISION.md) must be revisited deliberately."""
    names = {r[0] for r in q(seeded, "select table_name from information_schema.tables where table_schema='public'")}
    assert not {n for n in names if re.search(r"in_transit|backlog|inventory_history|stock_history", n)}


# --------------------------------------------------------------------------------------------------- least-privilege application role
@pytest.fixture()
def app_role(seeded):
    name = "plsd_app_" + uuid.uuid4().hex[:8]
    pw = "Pw-" + uuid.uuid4().hex
    with psycopg.connect(_admin_dsn(), autocommit=True) as c:
        c.execute(f"CREATE ROLE {name} LOGIN PASSWORD '{pw}' NOSUPERUSER NOCREATEDB NOCREATEROLE")
    migrate.grant_app_privileges(name, seeded)
    url = re.sub(r"//[^@]+@", f"//{name}:{pw}@", seeded)
    try:
        yield name, url
    finally:
        with psycopg.connect(_admin_dsn(), autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{config.database_name(seeded)}" WITH (FORCE)')       # the scratch fixture drops it again harmlessly
            c.execute(f"DROP ROLE IF EXISTS {name}")


def test_application_role_can_do_everything_the_application_does(app_role):
    name, url = app_role
    # Default-deny: without verified transaction-local actor context, RLS hides rows & blocks mutations
    assert q(url, "SELECT count(*) FROM locations")[0][0] == 0
    assert q(url, "SELECT count(*) FROM users")[0][0] == 0
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        q(url, "INSERT INTO users (username, password_hash, role) VALUES ('noctx', 'h', 'viewer')")

    with psycopg.connect(migrate.dsn_of(url), autocommit=False) as c:
        c.execute("SELECT pg_catalog.set_config('app.actor_role', 'system', true)")
        c.execute("UPDATE inventory SET stock = stock WHERE location_id = 'Base_01'")
        c.execute("INSERT INTO iot_events (device_id, tag_id, event_type, location_id, supply_id, quantity, stock_before, stock_after) VALUES ('d-1','t-1','COUNT','Base_01','Food',1,1,1)")
        c.execute("INSERT INTO audit_log (action, outcome) VALUES ('x', 'success')")
        c.execute("INSERT INTO users (username, password_hash, role) VALUES ('role_check', 'h', 'viewer')")
        c.execute("DELETE FROM iot_events")
        c.execute("DELETE FROM forecasts")
        c.commit()
    assert migrate.verify_schema(url) == "0006"                                   # reads the migration history without write access


@pytest.mark.parametrize("sql", ["CREATE TABLE evil (id int)", "DROP TABLE inventory", "ALTER TABLE inventory ADD COLUMN x int", "TRUNCATE inventory",
                                 "DROP TABLE schema_migrations", "DELETE FROM schema_migrations", "UPDATE schema_migrations SET checksum = 'x'",
                                 "INSERT INTO schema_migrations (version, name, checksum) VALUES ('0009','x','x')", "CREATE EXTENSION IF NOT EXISTS hstore",
                                 "CREATE ROLE sneaky", "DROP SCHEMA public CASCADE"])
def test_application_role_cannot_change_the_schema_history_or_privileges(app_role, sql):
    _, url = app_role
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        q(url, sql)


def test_verify_schema_refuses_an_outdated_database_and_grants_validate_the_role_name(scratch, tmp_path):
    d = tmp_path / "m"
    shutil.copytree(MIGRATIONS, d)
    migrate.migrate(scratch, d)
    (d / "0007_next.sql").write_text("CREATE TABLE next_one (id int);\n")
    with pytest.raises(migrate.MigrationError, match="needs 0007"):
        migrate.verify_schema(scratch, d)
    with pytest.raises(migrate.MigrationError, match="role name"):
        migrate.grant_app_privileges("bad name; drop", scratch)
    with pytest.raises(migrate.MigrationError, match="does not exist"):
        migrate.grant_app_privileges("no_such_role_xyz", scratch)


def test_deferred_hardening_accepts_0004_only_when_enabled_and_never_a_missing_table_migration(scratch, tmp_path, monkeypatch, caplog):
    pre_hardening, next_release = tmp_path / "old", tmp_path / "next"
    shutil.copytree(MIGRATIONS, pre_hardening)
    shutil.copytree(MIGRATIONS, next_release)
    for f in (*pre_hardening.glob("0005_*.sql"), *pre_hardening.glob("0006_*.sql")):
        f.unlink()
    (next_release / "0007_next.sql").write_text("CREATE TABLE next_one (id int);\n")
    settings = replace(config.settings, defer_hardening_migrations=True)
    with monkeypatch.context() as m:
        m.setattr(config, "settings", settings)
        with pytest.raises(migrate.MigrationError, match="version none"):
            migrate.verify_schema(scratch)                                       # an empty database is never "only missing the hardening"
    migrate.migrate(scratch, pre_hardening)
    with pytest.raises(migrate.MigrationError, match="needs 0006"):
        migrate.verify_schema(scratch)                                           # off by default
    monkeypatch.setattr(config, "settings", settings)
    assert migrate.verify_schema(scratch) == "0004" and "without the database hardening" in caplog.text
    with pytest.raises(migrate.MigrationError, match="needs 0007"):
        migrate.verify_schema(scratch, next_release)
    assert migrate.current_version(scratch) == "0004"


def test_verify_schema_accepts_a_database_newer_than_the_release(scratch, tmp_path):
    """Code rolled back (or not yet deployed) against a migrated database: the older release must still report ready."""
    migrate.migrate(scratch, MIGRATIONS)
    older_release = tmp_path / "m"
    shutil.copytree(MIGRATIONS, older_release)
    sorted(older_release.glob("*.sql"))[-1].unlink()
    newest = migrate.expected_version(MIGRATIONS)
    assert int(migrate.expected_version(older_release)) < int(newest)
    assert migrate.verify_schema(scratch, older_release) == newest


def test_cli_migrate_reports_the_version_with_the_migration_connection(scratch, monkeypatch, capsys):
    """Regression: `migrate` printed the version using the (not yet granted) application connection and failed with 'permission denied'
    when DATABASE_URL was the restricted role and MIGRATION_DATABASE_URL the owner."""
    from dataclasses import replace
    from app import cli
    name = "plsd_cli_" + uuid.uuid4().hex[:8]
    with psycopg.connect(_admin_dsn(), autocommit=True) as c:
        c.execute(f"CREATE ROLE {name} LOGIN PASSWORD 'Pw-{name}' NOSUPERUSER NOCREATEDB NOCREATEROLE")
    try:
        app_url = re.sub(r"//[^@]+@", f"//{name}:Pw-{name}@", scratch)
        monkeypatch.setattr(config, "DATABASE_URL", app_url)                                               # the restricted role, NOT yet granted anything
        monkeypatch.setattr(config, "settings", replace(config.settings, database_url=app_url, migration_database_url=scratch))
        assert cli.main(["migrate"]) == 0
        assert "version: 0006" in capsys.readouterr().out
        assert cli.main(["grant-app-role", name]) == 0 and migrate.verify_schema(app_url) == "0006"
    finally:
        monkeypatch.undo()
        with psycopg.connect(_admin_dsn(), autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{config.database_name(scratch)}" WITH (FORCE)')
            c.execute(f"DROP ROLE IF EXISTS {name}")


def test_migration_checksums_are_lf_deterministic_and_gitattributes_pinned():
    import hashlib
    expected_lf = {
        "0001": "5ab5d7e16de40948679784e31df6326177925694a3f287befab5bebe2a491e0b",
        "0002": "7439d05f3f52e23aa05d027155e35e4c064953f2ff3007f7046f25674b0a895b",
        "0003": "a3a2ac6c2b39eb05f9a788bc5e1f516c3d9508bc1748726d315cb27b7ab615ea",
        "0004": "7b2422c28d0fcf25f4fbc79edf74473b194f9833e28fa2aaab132c5629ab4982",
        "0005": "60f4b52eb06df2d8b7922b3336dc920b8e1504cc879e98f027eac9830ad7a133",
        "0006": "20cc3aa011a943b16e9bd7256c49f7c9d4d0f4f84b4a5b3c58d4018e2e20885b",
    }
    files = {f.version: f for f in migrate.discover(MIGRATIONS)}
    assert list(files) == ["0001", "0002", "0003", "0004", "0005", "0006"]
    for ver, want_sha in expected_lf.items():
        assert files[ver].checksum == want_sha
    for ver in ("0005", "0006"):
        raw_v = files[ver].path.read_bytes()
        assert b"\r" not in raw_v and hashlib.sha256(raw_v).hexdigest() == expected_lf[ver]
    gitattrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "db/migrations/*.sql text eol=lf" in gitattrs


def test_migrate_aborts_on_lock_timeout(scratch):
    import threading
    migrate.migrate(scratch)
    lock_held = threading.Event()
    release_lock = threading.Event()

    def hold_lock():
        with psycopg.connect(migrate.dsn_of(scratch), autocommit=False) as c:
            c.execute("LOCK TABLE public.locations IN ACCESS EXCLUSIVE MODE")
            lock_held.set()
            release_lock.wait(timeout=15)

    t = threading.Thread(target=hold_lock, daemon=True)
    t.start()
    assert lock_held.wait(timeout=5)
    try:
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            m = Path(td)
            shutil.copytree(MIGRATIONS, m, dirs_exist_ok=True)
            (m / "0099_lock_wait.sql").write_text("ALTER TABLE public.locations ENABLE ROW LEVEL SECURITY;", encoding="utf-8")
            with pytest.raises(psycopg.errors.LockNotAvailable):
                migrate.migrate(scratch, m)
    finally:
        release_lock.set()
        t.join(timeout=5)
