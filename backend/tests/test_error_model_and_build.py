"""Audit W-2 / W-3: build provenance and the HTTP error model. No database needed.

The error handlers are exercised through a throwaway FastAPI app that reuses the production handler table, so the real
exception-class dispatch (most specific class wins) is tested without adding routes to the production app.
"""

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import DataError, IntegrityError, InterfaceError, OperationalError, ProgrammingError, TimeoutError as SATimeoutError

import app.main as app_main
from app import buildinfo
from app.database import get_db
from app.errors import NotReadyError


# ------------------------------------------------------------------------------------------------------------- build provenance
@pytest.mark.parametrize(
    "env,expected",
    [
        ({"GIT_SHA": "03D652A1B2C3D4E5F60718293A4B5C6D7E8F9012"}, "03d652a1b2c3d4e5f60718293a4b5c6d7e8f9012"),
        ({"GIT_SHA": "03d652a"}, "03d652a"),
        ({"GIT_SHA": "unknown", "RENDER_GIT_COMMIT": "7ae8532deadbeef"}, "7ae8532deadbeef"),  # image default falls back to Render's value
        ({"RENDER_GIT_COMMIT": "abc1234"}, "abc1234"),
        ({"GIT_SHA": "$(rm -rf /)"}, "unknown"),  # never echoes arbitrary input
        ({"GIT_SHA": "03d65"}, "unknown"),
        ({}, "unknown"),
    ],
)
def test_git_sha_accepts_only_hex_commit_ids(env, expected):
    assert buildinfo.git_sha(env) == expected


class _DeadSession:
    def execute(self, *a, **k):
        raise OperationalError("select 1", {}, Exception("connection refused"))


@pytest.fixture()
def no_db_client():
    def _dead():
        yield _DeadSession()

    app_main.app.dependency_overrides[get_db] = _dead
    try:
        yield TestClient(app_main.app)  # not used as a context manager: no lifespan, so no bootstrap or database connection
    finally:
        app_main.app.dependency_overrides.pop(get_db, None)


def test_health_reports_build_even_when_the_database_is_down(no_db_client, monkeypatch):
    monkeypatch.setattr(buildinfo, "GIT_SHA", "03d652a")
    r = no_db_client.get("/api/health")
    assert r.status_code == 503 and r.json()["status"] == "degraded"
    assert r.json()["build"] == {"git_sha": "03d652a", "api_version": app_main.app.version}


# ------------------------------------------------------------------------------------------------------------------ error model
def _pg(exc_cls, msg="x"):
    return exc_cls(msg)


CASES = [
    ("operational", OperationalError("select 1", {}, Exception("could not connect to server at 10.0.0.5")), 503, "DB_UNAVAILABLE"),
    ("interface", InterfaceError("select 1", {}, Exception("connection already closed")), 503, "DB_UNAVAILABLE"),
    (
        "integrity",
        IntegrityError("insert", {}, _pg(psycopg.errors.UniqueViolation, "duplicate key value violates unique constraint users_pkey")),
        409,
        "CONFLICT",
    ),
    (
        "rls",
        ProgrammingError("update", {}, _pg(psycopg.errors.InsufficientPrivilege, "new row violates row-level security policy for table inventory")),
        403,
        "FORBIDDEN",
    ),
    ("syntax", ProgrammingError("selec", {}, _pg(psycopg.errors.SyntaxError, "syntax error at or near selec")), 500, "INTERNAL_ERROR"),
    ("data", DataError("insert", {}, _pg(psycopg.errors.StringDataRightTruncation, "value too long")), 422, "INVALID_INPUT"),
    ("not_ready", NotReadyError("database is not seeded (host 10.0.0.5)"), 503, "NOT_READY"),
    ("pool_timeout", SATimeoutError("QueuePool limit of size 5 overflow 5 reached, connection timed out at 10.0.0.5"), 503, "DB_UNAVAILABLE"),
    ("runtime", RuntimeError("unexpected state in engine at 10.0.0.5"), 500, "INTERNAL_ERROR"),
]


@pytest.fixture(scope="module")
def raising_client():
    mini = FastAPI()
    mini.exception_handlers.update(app_main.app.exception_handlers)
    by_name = {name: exc for name, exc, _, _ in CASES}

    @mini.get("/raise/{name}")
    def _raise(name: str):
        raise by_name[name]

    return TestClient(mini, raise_server_exceptions=False)


@pytest.mark.parametrize("name,exc,status,code", CASES, ids=[c[0] for c in CASES])
def test_exceptions_map_to_specific_statuses(raising_client, name, exc, status, code):
    r = raising_client.get(f"/raise/{name}")
    assert r.status_code == status and r.json()["code"] == code
    body = r.text
    for leak in ("10.0.0.5", "row-level security", "users_pkey", "syntax error", "selec"):
        assert leak not in body  # raw database / exception text never reaches the client


def test_classify_db_error_treats_invalidated_connections_as_outage():
    e = ProgrammingError("select 1", {}, Exception("server closed the connection unexpectedly"), connection_invalidated=True)
    assert app_main.classify_db_error(e)[:2] == (503, "DB_UNAVAILABLE")
