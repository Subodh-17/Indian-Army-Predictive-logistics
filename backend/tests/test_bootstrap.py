"""Start-up self-healing: a failed bootstrap (e.g. DB unreachable) is retried instead of leaving the API permanently unready."""
import pytest

from app import bootstrap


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
    assert bootstrap._is_auth_or_breaker_error(err) is True
