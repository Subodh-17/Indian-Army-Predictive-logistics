"""Start-up self-healing: a failed bootstrap (e.g. DB unreachable) is retried instead of leaving the API permanently unready."""
import socket
import struct
import threading
import time
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from app import bootstrap, database


def test_retry_until_ready_recovers_after_transient_failures(monkeypatch):
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError("PostgreSQL not reachable")
        return {"forecast_rows_created": 0}

    monkeypatch.setattr(bootstrap, "initialise", flaky)
    sleeps = []
    tries = bootstrap.retry_until_ready(interval=2.5, sleep=sleeps.append)
    assert tries == 3 and calls["n"] == 3 and sleeps == [2.5, 2.5]


def test_retry_until_ready_gives_up_after_max_attempts(monkeypatch):
    monkeypatch.setattr(bootstrap, "initialise", lambda: (_ for _ in ()).throw(RuntimeError("down")))
    with pytest.raises(RuntimeError, match="did not succeed after 3"):
        bootstrap.retry_until_ready(interval=0, max_attempts=3, sleep=lambda _: None)


def test_background_retry_is_not_started_twice(monkeypatch):
    monkeypatch.setitem(bootstrap._state, "retrying", True)
    started = []
    monkeypatch.setattr(bootstrap.threading, "Thread", lambda *a, **k: started.append(1))
    bootstrap.start_background_retry()
    assert started == []


def test_retry_until_ready_with_exponential_backoff(monkeypatch):
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 4:
            raise RuntimeError("PostgreSQL reconnecting...")
        return {"forecast_rows_created": 0}

    monkeypatch.setattr(bootstrap, "initialise", flaky)
    sleeps = []
    tries = bootstrap.retry_until_ready(interval=2.0, sleep=sleeps.append, backoff=True, max_interval=20.0)
    assert tries == 4 and calls["n"] == 4 and sleeps == [2.0, 4.0, 8.0]


def test_wait_for_db_stops_tight_retry_on_auth_or_circuit_breaker_error(monkeypatch):
    attempts = {"n": 0}
    sleeps = []

    class FakeAuthError(Exception):
        sqlstate = "28P01"

    class FakeEngine:
        def connect(self):
            attempts["n"] += 1
            raise FakeAuthError("password authentication failed for user")

    monkeypatch.setattr(bootstrap, "engine", FakeEngine())
    monkeypatch.setattr(bootstrap.time, "sleep", sleeps.append)
    with pytest.raises(RuntimeError, match="authentication/pooler failure"):
        bootstrap._wait_for_db()
    assert attempts["n"] == 1
    assert sleeps == []


def test_retry_until_ready_backs_off_on_auth_and_ecircuitbreaker_errors(monkeypatch):
    errors = [
        RuntimeError("password authentication failed for user 'plsd_app'"),
        RuntimeError("ECIRCUITBREAKER: too many authentication failures"),
    ]
    calls = {"n": 0}

    def flaky():
        idx = calls["n"]
        calls["n"] += 1
        if idx < len(errors):
            raise errors[idx]
        return {"forecast_rows_created": 0}

    monkeypatch.setattr(bootstrap, "initialise", flaky)
    sleeps = []
    tries = bootstrap.retry_until_ready(interval=2.0, sleep=sleeps.append, backoff=True)
    assert tries == 3
    assert sleeps == [bootstrap.AUTH_RETRY_INTERVAL_SECONDS, bootstrap.AUTH_RETRY_INTERVAL_SECONDS]


def test_is_auth_or_breaker_error_traverses_both_orig_and_cause():
    class AuthRoot(Exception):
        sqlstate = "28P01"

    class Wrapper(Exception):
        def __init__(self, msg, orig):
            super().__init__(msg)
            self.orig = orig

    err = Wrapper("outer", RuntimeError("unrelated orig"))
    err.__cause__ = AuthRoot("auth failed")
    assert database.is_auth_or_breaker_error(err) is True


class RefusingServer:
    """Speaks only the PostgreSQL start-up handshake and refuses every login, so the tests see the errors psycopg really raises."""

    accept_after = None                      # accept logins once this many were refused

    def __init__(self, sqlstate, message, hint=""):
        body = f"SFATAL\0VFATAL\0C{sqlstate}\0M{message}\0".encode() + (f"H{hint}\0".encode() if hint else b"") + b"\0"
        self.reply = b"E" + struct.pack("!I", len(body) + 4) + body
        self.logins = 0
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.url = f"postgresql+psycopg://plsd_app:x@127.0.0.1:{self.sock.getsockname()[1]}/x_test?sslmode=disable&gssencmode=disable"
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:                  # closed at the end of the test
                return
            with conn:
                conn.recv(4096)
                self.logins += 1
                if self.accept_after is not None and self.logins > self.accept_after:
                    conn.sendall(b"R" + struct.pack("!II", 8, 0) + b"Z" + struct.pack("!I", 5) + b"I")      # AuthenticationOk, ReadyForQuery
                    conn.recv(4096)                                                                         # until the client disconnects
                else:
                    conn.sendall(self.reply)


@pytest.fixture()
def refusing(monkeypatch):
    servers = []

    def start(sqlstate="28P01", message='password authentication failed for user "plsd_app"', hint=""):
        srv = RefusingServer(sqlstate, message, hint)
        servers.append(srv)
        srv.engine = create_engine(srv.url)
        event.listen(srv.engine, "do_connect", database.guarded_connect)
        monkeypatch.setattr(database, "_blocked_until", 0.0)
        monkeypatch.setattr(bootstrap, "engine", srv.engine)
        monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=srv.engine, expire_on_commit=False))
        return srv

    yield start
    for srv in servers:
        srv.sock.close()
        srv.engine.dispose()


@pytest.mark.parametrize("sqlstate, message", [
    ("28P01", 'password authentication failed for user "plsd_app"'),
    ("28000", 'role "plsd_app" is not permitted to log in'),
    ("28000", 'role "plsd_app" does not exist'),
    ("28000", 'no pg_hba.conf entry for host "10.0.0.1", user "plsd_app", database "postgres", no encryption'),
    ("XX000", "Tenant or user not found"),
    ("XX000", "(ENOTFOUND) tenant/user plsd_app.ref not found"),
    ("XX000", "(EAUTHQUERY) user not found in the database"),
    ("XX000", "(EAUTHQUERY) unsupported or invalid secret format"),
    ("XX000", '(EINVALIDUSERINFO) Authentication error, reason: "Invalid format for user or db_name"'),
    ("XX000", "(ENOIDENTIFIER) no tenant identifier provided (external_id or sni_hostname required)"),
    ("XX000", "(EADDRNOTALLOWED) address not in tenant allow_list: {10, 0, 0, 1}"),
    ("XX000", "(ESSLREQUIRED) SSL connection is required for user: plsd_app"),
    ("XX000", "(ECIRCUITBREAKER) too many authentication failures, new connections are temporarily blocked"),
    ("XX000", "Circuit breaker open: too many failed attempts to connect to the database, new connections are temporarily blocked"),
])
def test_refused_logins_from_the_real_driver_stop_the_tight_retry(refusing, sqlstate, message):
    srv = refusing(sqlstate, message)
    with pytest.raises(OperationalError) as ei:
        srv.engine.connect()
    assert database.is_auth_or_breaker_error(ei.value)
    with pytest.raises(RuntimeError, match="authentication/pooler failure"):
        bootstrap._wait_for_db()
    assert srv.logins == 1


@pytest.mark.parametrize("sqlstate, message", [
    ("57P03", "the database system is starting up"),
    ("53300", "sorry, too many clients already"),
    ("3D000", 'database "x_test" does not exist'),
    ("XX000", "(EMAXCONNSESSION) max clients reached in session mode - max clients are limited to pool_size: 15"),
    ("08006", "(EAUTHTIMEOUT) timeout while waiting for message"),
    ("XX000", "(EAUTHQUERY) auth_query secret check timed out"),
])
def test_other_connection_errors_do_not_block_later_attempts(refusing, sqlstate, message):
    srv = refusing(sqlstate, message)
    for _ in range(2):
        with pytest.raises(OperationalError) as ei:
            srv.engine.connect()
        assert not database.is_auth_or_breaker_error(ei.value)
    assert srv.logins == 2


def test_one_login_attempt_until_the_backoff_ends(refusing, monkeypatch):
    """Start-up, its first retry, probes and page requests share one back-off: together they send a single bad login."""
    from fastapi.testclient import TestClient
    from app import main

    srv = refusing()
    retrying = threading.Event()
    waits = []
    monkeypatch.setattr(bootstrap, "_state", {**bootstrap._state, "ready": False, "retrying": False})
    monkeypatch.setattr(bootstrap, "time", SimpleNamespace(time=time.time, sleep=waits.append))
    monkeypatch.setattr(bootstrap, "retry_until_ready", lambda *a, **k: retrying.set())
    with TestClient(main.app) as c:
        assert retrying.wait(5)
        assert waits == [database.AUTH_RETRY_INTERVAL_SECONDS] and srv.logins == 1
        for path in ("/api/health/ready", "/api/health", "/api/dashboard"):
            assert c.get(path).status_code == 503
        assert srv.logins == 1

        monkeypatch.setattr(database, "_blocked_until", time.monotonic() - 1)      # the back-off is over: one new attempt, then blocked again
        for _ in range(3):
            assert c.get("/api/health/ready").status_code == 503
        assert srv.logins == 2


def _connect_all(connect, n):
    """Call connect() from n threads at the same moment; returns the errors."""
    barrier, errors = threading.Barrier(n), []

    def one():
        barrier.wait()
        try:
            connect()
        except database.psycopg.Error as e:
            errors.append(e)

    threads = [threading.Thread(target=one) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    return errors


def test_a_burst_of_requests_sends_one_login(refusing):
    srv = refusing()
    dsn = srv.url.replace("+psycopg", "")
    assert len(_connect_all(lambda: database.guarded_connect(srv.engine.dialect, None, (dsn,), {}), 20)) == 20
    assert srv.logins == 1


def test_a_healthy_burst_connects_every_caller(monkeypatch):
    monkeypatch.setattr(database, "_blocked_until", 0.0)
    dialect = SimpleNamespace(connect=lambda: "connection")
    assert _connect_all(lambda: database.guarded_connect(dialect, None, (), {}), 20) == []


def test_the_application_engine_uses_the_guard_and_a_connect_timeout(monkeypatch):
    seen = []

    def refuse(*args, **kwargs):
        seen.append(kwargs)
        raise database.psycopg.OperationalError('password authentication failed for user "x"')

    monkeypatch.setattr(database, "_blocked_until", 0.0)
    monkeypatch.setattr(database.engine.dialect, "connect", refuse)
    for expected in ("password authentication failed", "temporarily blocked"):
        with pytest.raises(database.psycopg.OperationalError, match=expected):
            database.engine.pool.recreate().connect()
    assert len(seen) == 1 and seen[0]["connect_timeout"] == database.CONNECT_TIMEOUT_SECONDS
    assert seen[0]["keepalives"] == 1
    assert seen[0]["keepalives_idle"] == database.KEEPALIVES_IDLE_SECONDS
    assert seen[0]["keepalives_interval"] == database.KEEPALIVES_INTERVAL_SECONDS
    assert seen[0]["keepalives_count"] == database.KEEPALIVES_COUNT
    assert seen[0]["tcp_user_timeout"] == database.TCP_USER_TIMEOUT_MS


def test_waiting_for_another_login_is_bounded_and_is_not_an_auth_failure(monkeypatch):
    monkeypatch.setattr(database, "LOGIN_WAIT_SECONDS", 0.05)
    monkeypatch.setattr(database, "_blocked_until", 0.0)
    dialect = SimpleNamespace(connect=lambda: "connection")
    with database._login_lock:                                                    # another caller's login hangs
        with pytest.raises(database.psycopg.OperationalError, match="still waiting") as ei:
            database.guarded_connect(dialect, None, (), {})
    assert not database.is_auth_or_breaker_error(ei.value) and database._blocked_until == 0.0
    assert database.guarded_connect(dialect, None, (), {}) == "connection"


def test_only_one_caller_tests_the_login_when_the_backoff_ends(monkeypatch):
    """The others fail at once: waiting would fill the connection pool, whose queue then stalls further requests for 30 seconds."""
    monkeypatch.setattr(database, "_blocked_until", time.monotonic() - 1)
    calls = []

    class Dialect:
        def connect(self):
            calls.append(1)
            if len(calls) == 1:                                                   # a second request arrives while the first login is in progress
                started = time.monotonic()
                with pytest.raises(database.psycopg.OperationalError, match="still waiting"):
                    database.guarded_connect(self, None, (), {})
                assert time.monotonic() - started < 1
            return "connection"

    assert database.guarded_connect(Dialect(), None, (), {}) == "connection"
    assert calls == [1] and database._blocked_until == 0.0                         # success ends the single-caller mode


STALE_POOLER = "The password for this user was recently changed. Retry the connection."       # Supavisor's hint when its cached secret was old


def test_a_login_refused_because_the_pooler_was_stale_is_retried_at_once(refusing):
    srv = refusing(hint=STALE_POOLER)
    srv.accept_after = 1
    database.guarded_connect(srv.engine.dialect, None, (srv.url.replace("+psycopg", ""),), {}).close()
    assert srv.logins == 2 and database._blocked_until == 0.0


def test_a_stale_pooler_refusal_is_retried_only_once(refusing):
    srv = refusing(hint=STALE_POOLER)
    for _ in range(3):
        with pytest.raises(OperationalError):
            srv.engine.connect()
    assert srv.logins == 2 and database._blocked_until > time.monotonic()
