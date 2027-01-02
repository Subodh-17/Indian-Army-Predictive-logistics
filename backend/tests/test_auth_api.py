"""Authentication, role-based authorisation, sessions, CSRF, lockout, user management and audit trail (real FastAPI app + PostgreSQL)."""

import os
import re
import subprocess
import sys
import time
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import auth, config, models as m, security as sec
from app.database import SessionLocal
from .conftest import TEST_PASSWORD

IOT = dict(device_id="ESP32-SIM-01", tag_id="RFID-SIM-1234", event_type="COUNT", location_id="Base_04", supply_id="Medical", quantity=1234)


def login(app, name="t_viewer", password=TEST_PASSWORD, **kw):
    c = TestClient(app, raise_server_exceptions=False, **kw)
    return c, c.post("/api/auth/login", json={"username": name, "password": password})


@pytest.fixture()
def app(app_ctx):
    return app_ctx[0]


@pytest.fixture(autouse=True)
def fresh_limiters():
    auth.configure_limiters(5, 900)
    yield
    auth.configure_limiters(config.settings.login_max_failures, config.settings.login_window_seconds)


# ------------------------------------------------------------------------------------------------------- evaluator & auth matrix
PUBLIC_EVALUATOR_ENDPOINTS = [
    "/api/dashboard",
    "/api/locations",
    "/api/locations/Base_04",
    "/api/inventory",
    "/api/inventory/projection?location=Base_04&supply=Medical",
    "/api/inventory/stock",
    "/api/inventory/risk-basis",
    "/api/alerts",
    "/api/forecast",
    "/api/vehicles",
    "/api/routes",
    "/api/routes/live-weather",
    "/api/routes/compare?destination=Base_04",
    "/api/priority",
    "/api/priority/weights",
    "/api/allocation",
    "/api/insights",
    "/api/iot/events",
    "/api/iot/feed",
    "/api/simulation/runs",
    "/api/simulation/preview?demand=0.1",
    "/api/ml/models",
    "/api/ml/evaluation",
    "/api/health/detail",
]

PROTECTED_ENDPOINTS = [
    ("get", "/api/auth/me", None),
    ("post", "/api/auth/logout", None),
    ("post", "/api/auth/change-password", {"current_password": "x", "new_password": "y"}),
    ("post", "/api/inventory/entries", {}),
    ("post", "/api/iot/update", IOT),
    ("post", "/api/iot/simulate", {"count": 1}),
    ("post", "/api/iot/reset", None),
    ("post", "/api/forecast/recompute", None),
    ("post", "/api/simulation/run", {"demand_increase": 0.1}),
    ("post", "/api/ml/shortage-risk", {"demand": [1] * 28, "on_hand": [1] * 28, "in_transit": [1] * 28, "backlog": [0] * 28, "new_backlog": [0] * 28}),
    ("get", "/api/users", None),
    ("post", "/api/users", {"username": "x_user", "password": "Aa1-long-enough-pw"}),
    ("patch", "/api/users/1", {"role": "viewer"}),
    ("get", "/api/audit-log", None),
]


@pytest.mark.parametrize("url", PUBLIC_EVALUATOR_ENDPOINTS)
def test_every_evaluator_read_endpoint_allows_anonymous_access(anon_client, url):
    r = anon_client.get(url)
    assert r.status_code == 200, (url, r.status_code, r.text[:100])


@pytest.mark.parametrize("method,url,body", PROTECTED_ENDPOINTS)
def test_every_protected_endpoint_rejects_anonymous_access(anon_client, method, url, body):
    r = getattr(anon_client, method)(url, **({"json": body} if body is not None else {}))
    assert r.status_code == 401, (url, r.status_code)
    assert r.json().get("code") == "AUTH_REQUIRED", (url, r.json())
    assert r.headers.get("www-authenticate") == "Bearer"


# Who may use each protected address; "signed in" means any role.
NEEDS = {
    "/api/auth/me": None,
    "/api/auth/logout": None,
    "/api/auth/change-password": None,
    "/api/ml/shortage-risk": "viewer",
    "/api/inventory/entries": "operator",
    "/api/iot/update": "operator",
    "/api/iot/simulate": "operator",
    "/api/simulation/run": "operator",
    "/api/iot/reset": "admin",
    "/api/forecast/recompute": "admin",
    "/api/users": "admin",
    "/api/users/1": "admin",
    "/api/audit-log": "admin",
}
# Public addresses with a test of their own.
OTHER_PUBLIC = {
    ("GET", u)
    for u in (
        "/health",
        "/ready",
        "/api/health",
        "/api/health/live",
        "/api/health/ready",
        "/api/auth/session",
        "/api/report",
        "/api/dashboard/summary",
        "/api/simulation/compare",
    )
} | {("POST", "/api/auth/login")}


@pytest.mark.parametrize("method,url,body", [e for e in PROTECTED_ENDPOINTS if NEEDS[e[1]] in ("operator", "admin")])
def test_a_lower_role_is_refused(viewer_client, operator_client, method, url, body):
    for c in [viewer_client] + [operator_client] * (NEEDS[url] == "admin"):
        r = getattr(c, method)(url, **({"json": body} if body is not None else {}))
        assert r.status_code == 403 and r.json()["code"] == "FORBIDDEN", (url, r.status_code)


def test_every_address_is_in_one_of_these_lists(app):
    """A new address fails here until someone decides who may use it."""
    listed = [("GET", u.split("?")[0]) for u in PUBLIC_EVALUATOR_ENDPOINTS] + [(m.upper(), u) for m, u, _ in PROTECTED_ENDPOINTS] + list(OTHER_PUBLIC)
    schema = app.openapi()["paths"]
    addresses = {(m.upper(), path) for path, ops in schema.items() for m in ops}
    missing = {(m, p) for m, p in addresses if not any(m == lm and re.fullmatch(re.sub(r"\{\w+\}", "[^/]+", p), lu) for lm, lu in listed)}
    assert not missing


def test_health_detail_redacts_target_for_evaluator_and_viewer(anon_client, viewer_client, client):
    anon_hd = anon_client.get("/api/health/detail").json()
    assert "target" not in anon_hd["database"], "Database target host string leaked to anonymous evaluator"
    assert anon_hd["environment"] == "test"
    assert anon_hd["database"]["schema_version"] is None
    assert anon_hd["startup"]["attempts"] is None and anon_hd["startup"]["last_error"] is None and anon_hd["startup"]["last_success_at"] is None
    assert anon_hd["operational"]["counters"] == {} and anon_hd["operational"]["timestamps"] == {}
    assert "process_started_at" not in anon_hd["operational"] and "uptime_seconds" in anon_hd["operational"]
    for sec_name in ("demand_forecast", "shortage_risk"):
        art = anon_hd["models"][sec_name].get("artefact")
        if art is not None:
            assert "sha256" not in art

    v_hd = viewer_client.get("/api/health/detail").json()
    assert "target" not in v_hd["database"], "Database target host string leaked to viewer"
    assert v_hd["database"]["schema_version"] == "0006"
    assert isinstance(v_hd["startup"]["attempts"], int) and "process_started_at" in v_hd["operational"]

    a_hd = client.get("/api/health/detail").json()
    assert "target" in a_hd["database"], "Database target missing for administrator"
    assert a_hd["database"]["schema_version"] == "0006"


def test_session_probe_is_always_200_and_reports_state(app, anon_client):
    assert anon_client.get("/api/auth/session").json() == {"authenticated": False}
    c, r = login(app)
    j = c.get("/api/auth/session").json()
    assert j["authenticated"] is True and j["user"]["username"] == "t_viewer" and j["csrf_token"] == r.json()["csrf_token"]


def test_public_health_endpoints(anon_client):
    assert anon_client.get("/api/health/live").status_code == 200
    assert anon_client.get("/api/health/ready").status_code == 200
    h = anon_client.get("/api/health")
    assert h.status_code == 200 and h.json()["database"] == {"connected": True}  # anonymous: no versions, no row counts
    assert "postgis" not in h.text and "counts" not in h.text


# ------------------------------------------------------------------------------------------------------------------------ roles
def test_role_matrix(viewer_client, operator_client, client):
    v, o, a = viewer_client, operator_client, client
    # viewer: read-only (and the stateless model check)
    assert v.get("/api/dashboard").status_code == 200 and v.get("/api/health/detail").status_code == 200
    assert v.post(
        "/api/ml/shortage-risk", json={"demand": [1] * 28, "on_hand": [1] * 28, "in_transit": [1] * 28, "backlog": [0] * 28, "new_backlog": [0] * 28}
    ).status_code in (200, 503)
    for method, url, body in [
        ("post", "/api/iot/update", IOT),
        ("post", "/api/iot/simulate", {"count": 1}),
        ("post", "/api/simulation/run", {}),
        ("post", "/api/iot/reset", None),
        ("post", "/api/forecast/recompute", None),
        ("get", "/api/users", None),
    ]:
        r = getattr(v, method)(url, **({"json": body} if body is not None else {}))
        assert r.status_code == 403 and r.json()["code"] == "FORBIDDEN", (url, r.status_code)
    # operator: events and simulations, but no admin functions
    assert o.post("/api/simulation/run", json={"demand_increase": 0.1}).status_code == 200
    assert o.post("/api/iot/update", json=IOT).status_code == 200
    for method, url, body in [
        ("post", "/api/iot/reset", None),
        ("post", "/api/forecast/recompute", None),
        ("get", "/api/users", None),
        ("get", "/api/audit-log", None),
    ]:
        r = getattr(o, method)(url, **({"json": body} if body is not None else {}))
        assert r.status_code == 403, (url, r.status_code)
    assert a.post("/api/iot/reset").status_code == 200 and a.get("/api/users").status_code == 200


def test_a_user_cannot_read_or_change_another_users_account(viewer_client, operator_client, client):
    accounts = {u["username"]: u for u in client.get("/api/users").json()}
    for name, c in {"t_viewer": viewer_client, "t_operator": operator_client}.items():
        for other in accounts.values():
            for body in ({"role": "admin"}, {"is_active": False}, {"password": "Taken-over-pass-1"}):
                assert c.patch(f"/api/users/{other['id']}", json=body).status_code == 403, (name, other["username"], body)
        assert c.get("/api/users").status_code == 403 and c.get("/api/audit-log").status_code == 403
        assert c.get("/api/auth/me").json()["user"]["username"] == name
    assert {u["username"]: u for u in client.get("/api/users").json()} == accounts


def test_denied_actions_are_audited(viewer_client, client):
    viewer_client.post("/api/iot/reset")
    rows = client.get("/api/audit-log?limit=20").json()
    assert any(r["action"] == "forbidden" and r["actor"] == "t_viewer" and r["outcome"] == "denied" for r in rows)


# ---------------------------------------------------------------------------------------------------------------------- login
def test_login_success_sets_hardened_cookie_and_returns_csrf(app):
    c, r = login(app)
    assert r.status_code == 200
    j = r.json()
    assert j["user"]["username"] == "t_viewer" and j["user"]["role"] == "viewer" and "password" not in r.text and "hash" not in r.text
    sc = r.headers["set-cookie"].lower()
    assert "httponly" in sc and "samesite=strict" in sc and "path=/" in sc and r.headers["cache-control"] == "no-store"
    assert j["csrf_token"] and j["expires_at"]


def test_login_failures_are_uniform_and_do_not_reveal_which_part_was_wrong(app):
    _, bad_pw = login(app, "t_viewer", "wrong-password-xyz")
    _, no_user = login(app, "no_such_user_zz", "wrong-password-xyz")
    assert bad_pw.status_code == no_user.status_code == 401 and bad_pw.json() == no_user.json()
    assert bad_pw.json()["code"] == "INVALID_CREDENTIALS"


def test_login_lockout_after_repeated_failures_and_audit(app, client):
    for _ in range(5):
        assert login(app, "t_operator", "nope-nope-nope-1")[1].status_code == 401
    r = login(app, "t_operator", TEST_PASSWORD)[1]  # even the right password is refused during the lockout
    assert r.status_code == 429 and r.json()["code"] == "TOO_MANY_ATTEMPTS" and "retry-after" in r.headers
    assert any(a["action"] == "login" and a["outcome"] in ("failure", "denied") for a in client.get("/api/audit-log?limit=30").json())


def test_login_validation_does_not_echo_submitted_password(app):
    c = TestClient(app, raise_server_exceptions=False)
    secret = "p" * 300
    r = c.post("/api/auth/login", json={"username": "t_viewer", "password": secret})
    assert r.status_code == 422 and secret not in r.text and "input" not in r.text
    assert c.post("/api/auth/login", json={"username": "t_viewer", "password": "x", "role": "admin"}).status_code == 422  # unknown field refused


# --------------------------------------------------------------------------------------------------------------- tokens / sessions
def test_bearer_and_cookie_sessions_work_and_me_returns_identity(app):
    c, r = login(app)
    assert c.get("/api/auth/me").json()["user"]["username"] == "t_viewer"  # cookie jar
    b = TestClient(app, headers={"Authorization": "Bearer " + r.json()["access_token"]})
    assert b.get("/api/auth/me").json()["auth_via"] == "bearer"


def test_cookie_sessions_require_csrf_token_on_state_changes(app):
    c, r = login(app, "t_operator")
    csrf = r.json()["csrf_token"]
    assert c.post("/api/simulation/run", json={}).status_code == 403  # cookie, no token
    assert c.post("/api/simulation/run", json={}).json()["code"] == "CSRF_FAILED"
    assert c.post("/api/simulation/run", json={}, headers={"X-CSRF-Token": "0" * 40}).status_code == 403
    assert c.post("/api/simulation/run", json={}, headers={"X-CSRF-Token": csrf}).status_code == 200
    assert c.get("/api/dashboard").status_code == 200  # reads never need it


def test_csrf_token_of_one_session_does_not_work_for_another(app):
    c1, r1 = login(app, "t_operator")
    c2, r2 = login(app, "t_operator")
    assert c2.post("/api/simulation/run", json={}, headers={"X-CSRF-Token": r1.json()["csrf_token"]}).status_code == 403


def test_forged_expired_and_garbage_tokens_are_rejected(app):
    secret = config.settings.jwt_secret
    cases = [
        "garbage",
        jwt.encode({"sub": "1", "role": "admin"}, "wrong-key-wrong-key-wrong-key-wrong-key", algorithm="HS256"),
        sec.issue_token(secret, user_id=1, role="admin", token_version=0, minutes=1, now=time.time() - 7200)[0],
        jwt.encode({"sub": "1", "role": "admin"}, key=None, algorithm="none"),
    ]
    for t in cases:
        assert TestClient(app, headers={"Authorization": "Bearer " + t}).get("/api/auth/me").status_code == 401


def test_role_claim_in_token_is_not_trusted_the_database_role_wins(app, app_ctx):
    with SessionLocal() as db:
        uid = db.scalar(select(m.UserRow.id).where(m.UserRow.username == "t_viewer"))
        ver = db.scalar(select(m.UserRow.token_version).where(m.UserRow.username == "t_viewer"))
    forged, _ = sec.issue_token(config.settings.jwt_secret, user_id=uid, role="admin", token_version=ver, minutes=5)  # validly signed, lies about role
    c = TestClient(app, headers={"Authorization": "Bearer " + forged}, raise_server_exceptions=False)
    assert c.get("/api/users").status_code == 403


def test_logout_revokes_the_token_server_side(app):
    c, r = login(app, "t_operator")
    tok = r.json()["access_token"]
    csrf = r.json()["csrf_token"]
    assert c.post("/api/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 200
    assert TestClient(app, headers={"Authorization": "Bearer " + tok}).get("/api/auth/me").status_code == 401  # copied token is dead too
    # restore a working session for the remaining tests in this module
    assert login(app, "t_operator")[1].status_code == 200


def test_change_password_revokes_old_tokens_and_enforces_policy(app, client):
    created = client.post("/api/users", json={"username": "t_pwchange", "password": "Initial-pass-1234", "role": "viewer"})
    assert created.status_code == 201
    c, r = login(app, "t_pwchange", "Initial-pass-1234")
    old = r.json()["access_token"]
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    assert c.post("/api/auth/change-password", json={"current_password": "bad", "new_password": "New-pass-98765"}, headers=h).status_code == 403
    assert c.post("/api/auth/change-password", json={"current_password": "Initial-pass-1234", "new_password": "short"}, headers=h).status_code == 422
    ok = c.post("/api/auth/change-password", json={"current_password": "Initial-pass-1234", "new_password": "New-pass-98765"}, headers=h)
    assert ok.status_code == 200
    assert TestClient(app, headers={"Authorization": "Bearer " + old}).get("/api/auth/me").status_code == 401
    assert TestClient(app, headers={"Authorization": "Bearer " + ok.json()["access_token"]}).get("/api/auth/me").status_code == 200
    assert login(app, "t_pwchange", "Initial-pass-1234")[1].status_code == 401
    assert login(app, "t_pwchange", "New-pass-98765")[1].status_code == 200


def test_change_password_token_does_not_outlive_a_revocation_that_follows_the_commit(app, client):
    from sqlalchemy import event, update
    from app.database import engine

    uid = client.post("/api/users", json={"username": "t_pwrace", "password": "Initial-pass-1234", "role": "viewer"}).json()["id"]
    c, r = login(app, "t_pwrace", "Initial-pass-1234")

    def admin_revokes(_session):  # another transaction revokes every session right after the password change commits
        with engine.begin() as conn:
            conn.execute(update(m.UserRow).where(m.UserRow.id == uid).values(token_version=m.UserRow.token_version + 1))

    event.listen(SessionLocal, "after_commit", admin_revokes, once=True)
    out = c.post(
        "/api/auth/change-password",
        json={"current_password": "Initial-pass-1234", "new_password": "New-pass-98765"},
        headers={"X-CSRF-Token": r.json()["csrf_token"]},
    )
    assert out.status_code == 200
    with SessionLocal() as db:
        assert db.get(m.UserRow, uid).token_version == 2  # both bumps happened
    assert TestClient(app, headers={"Authorization": "Bearer " + out.json()["access_token"]}).get("/api/auth/me").status_code == 401


# ----------------------------------------------------------------------------------------------------------- user administration
def test_user_management_rules(client, app):
    assert client.post("/api/users", json={"username": "t_new", "password": "Brand-new-pass-1", "role": "operator"}).status_code == 201
    dup = client.post("/api/users", json={"username": "T_NEW", "password": "Brand-new-pass-1", "role": "viewer"})
    assert dup.status_code == 409 and dup.json()["code"] == "USER_EXISTS"  # case-insensitive uniqueness
    assert client.post("/api/users", json={"username": "x", "password": "Brand-new-pass-1"}).status_code == 422
    assert client.post("/api/users", json={"username": "bad name!", "password": "Brand-new-pass-1"}).status_code == 422
    assert client.post("/api/users", json={"username": "t_weak", "password": "short"}).json()["code"] == "WEAK_PASSWORD"
    assert (
        client.post("/api/users", json={"username": "t_extra", "password": "Brand-new-pass-1", "is_admin": True}).status_code == 422
    )  # mass assignment refused
    users = client.get("/api/users").json()
    assert all("password" not in u and "password_hash" not in u for u in users)
    uid = next(u["id"] for u in users if u["username"] == "t_new")
    assert client.patch(f"/api/users/{uid}", json={"role": "superuser"}).status_code == 422
    assert client.patch(f"/api/users/{uid}", json={"is_active": False}).json()["is_active"] is False
    assert login(app, "t_new", "Brand-new-pass-1")[1].status_code == 401  # deactivated users cannot sign in
    assert client.patch("/api/users/999999", json={"role": "viewer"}).status_code == 404


def test_the_last_active_administrator_cannot_be_removed(app, client):
    with SessionLocal() as db:
        admins = list(db.scalars(select(m.UserRow).where(m.UserRow.role == "admin", m.UserRow.is_active.is_(True))))
        spare = [a for a in admins if a.username != "t_admin"]
        for a in spare:
            a.is_active = False  # leave t_admin as the only active administrator
        db.commit()
        admin_id = db.scalar(select(m.UserRow.id).where(m.UserRow.username == "t_admin"))
    try:
        r = client.patch(f"/api/users/{admin_id}", json={"role": "viewer"})
        assert r.status_code == 409 and r.json()["code"] == "LAST_ADMIN"
        assert client.patch(f"/api/users/{admin_id}", json={"is_active": False}).status_code == 409
    finally:
        with SessionLocal() as db:
            for a in spare:
                db.get(m.UserRow, a.id).is_active = True
            db.commit()


def test_audit_log_never_contains_secrets(client):
    text = client.get("/api/audit-log?limit=500").text
    assert TEST_PASSWORD not in text and "scrypt$" not in text and "eyJ" not in text


def test_bootstrap_admin_is_created_only_when_no_users_exist(prepared_db, monkeypatch):
    with SessionLocal() as db:
        assert auth.ensure_bootstrap_admin(db) == "users-exist"  # the test users exist: nothing is created, nothing is overwritten


def test_optional_principal_resets_rls_context_to_evaluator_on_errors(monkeypatch):
    from fastapi import HTTPException
    from sqlalchemy.exc import DBAPIError
    from starlette.requests import Request
    from app.database import set_db_context

    class DummyDB:
        def __init__(self):
            self.info = {}
            self.rolled_back = 0

        def rollback(self):
            self.rolled_back += 1

        def in_transaction(self):
            return False

    req = Request({"type": "http", "method": "GET", "path": "/api/dashboard", "headers": []})
    for exc in (
        HTTPException(403, detail="CSRF_FAILED"),
        DBAPIError("SELECT 1", {}, RuntimeError("boom")),
    ):
        db = DummyDB()
        set_db_context(db, role="token_verify", actor_id=42)
        monkeypatch.setattr(auth, "_resolve", lambda r, d, _e=exc: (_ for _ in ()).throw(_e))
        assert auth.optional_principal(req, db) is None
        assert db.rolled_back == 1
        assert db.info["rls_ctx"] == {"role": "evaluator", "actor_id": "", "auth_username": ""}


def test_concurrent_admin_demotions_cannot_leave_zero_active_admins(app, client):
    from concurrent.futures import ThreadPoolExecutor
    import threading

    r1 = client.post("/api/users", json={"username": "t_admin_race1", "password": "Race-Admin-Pass-123!", "role": "admin"})
    r2 = client.post("/api/users", json={"username": "t_admin_race2", "password": "Race-Admin-Pass-123!", "role": "admin"})
    assert r1.status_code == 201 and r2.status_code == 201
    admin1_id, admin2_id = r1.json()["id"], r2.json()["id"]
    _, tok1 = login(app, "t_admin_race1", "Race-Admin-Pass-123!")
    _, tok2 = login(app, "t_admin_race2", "Race-Admin-Pass-123!")
    h1 = {"Authorization": "Bearer " + tok1.json()["access_token"]}
    h2 = {"Authorization": "Bearer " + tok2.json()["access_token"]}

    with SessionLocal() as db:
        all_admins = list(db.scalars(select(m.UserRow).where(m.UserRow.role == "admin", m.UserRow.is_active.is_(True))))
        spare = [a.id for a in all_admins if a.id not in (admin1_id, admin2_id)]
        for sid in spare:
            db.get(m.UserRow, sid).is_active = False
        db.commit()

    barrier = threading.Barrier(2)
    try:

        def demote(args):
            uid, hdr = args
            c = TestClient(app, headers=hdr)
            barrier.wait(timeout=5)
            return c.patch(f"/api/users/{uid}", json={"role": "viewer"}).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(demote, [(admin1_id, h1), (admin2_id, h2)]))
        assert sorted(statuses) == [200, 409], f"Expected exactly one success and one LAST_ADMIN 409, got {statuses}"
        with SessionLocal() as db:
            remaining = db.scalar(select(func.count()).select_from(m.UserRow).where(m.UserRow.role == "admin", m.UserRow.is_active.is_(True)))
            assert remaining == 1
    finally:
        with SessionLocal() as db:
            for sid in spare:
                db.get(m.UserRow, sid).is_active = True
            for uid in (admin1_id, admin2_id):
                u = db.get(m.UserRow, uid)
                if u is not None:
                    u.role = "admin"
                    u.is_active = True
            db.commit()


def test_optional_principal_survives_rollback_and_set_context_failure(monkeypatch):
    from sqlalchemy.exc import DBAPIError
    from starlette.requests import Request

    class BrokenDB:
        def __init__(self):
            self.info = {}

        def rollback(self):
            raise RuntimeError("socket closed")

        def in_transaction(self):
            return True

        def connection(self):
            raise DBAPIError("SELECT 1", {}, RuntimeError("connection dead"))

    req = Request({"type": "http", "method": "GET", "path": "/api/dashboard", "headers": []})
    db = BrokenDB()
    db.info["rls_ctx"] = {"role": "token_verify", "actor_id": "99", "auth_username": ""}
    monkeypatch.setattr(auth, "_resolve", lambda r, d: (_ for _ in ()).throw(DBAPIError("SELECT 1", {}, RuntimeError("boom"))))
    assert auth.optional_principal(req, db) is None
    assert db.info["rls_ctx"] == {"role": "evaluator", "actor_id": "", "auth_username": ""}


def test_admin_reset_beats_concurrent_change_password(app, client, monkeypatch):
    """S-02: if an admin resets a user's password while change_password is hashing, change_password must 409 and never overwrite."""
    uid = client.post("/api/users", json={"username": "t_s02_race", "password": "Initial-pass-1234", "role": "viewer"}).json()["id"]
    c, r = login(app, "t_s02_race", "Initial-pass-1234")
    stolen_tok = r.json()["access_token"]
    csrf = r.json()["csrf_token"]

    real_hash = auth.sec.hash_password
    fired = {"done": False}

    def hash_with_concurrent_admin_reset(password, log_n):
        hashed = real_hash(password, log_n)
        if not fired["done"]:
            fired["done"] = True
            res = client.patch(f"/api/users/{uid}", json={"password": "Admin-reset-pass-88"})
            assert res.status_code == 200
        return hashed

    monkeypatch.setattr(auth.sec, "hash_password", hash_with_concurrent_admin_reset)
    out = c.post(
        "/api/auth/change-password",
        json={"current_password": "Initial-pass-1234", "new_password": "New-attacker-pass-9"},
        headers={"X-CSRF-Token": csrf},
    )
    assert fired["done"] is True
    assert out.status_code == 409 and out.json()["code"] == "PASSWORD_CONFLICT"
    assert login(app, "t_s02_race", "Admin-reset-pass-88")[1].status_code == 200
    assert login(app, "t_s02_race", "New-attacker-pass-9")[1].status_code == 401
    assert login(app, "t_s02_race", "Initial-pass-1234")[1].status_code == 401
    assert TestClient(app, headers={"Authorization": "Bearer " + stolen_tok}).get("/api/auth/me").status_code == 401


def test_login_rehash_does_not_overwrite_concurrent_admin_reset(app, client, monkeypatch):
    """S-02: conditional rehash UPDATE during login must never clobber an admin password reset that committed mid-hash."""
    uid = client.post("/api/users", json={"username": "t_s02_rehash", "password": "Initial-pass-1234", "role": "viewer"}).json()["id"]
    real_hash = auth.sec.hash_password
    fired = {"done": False}

    def hash_with_concurrent_admin_reset(password, log_n):
        hashed = real_hash(password, log_n)
        if not fired["done"]:
            fired["done"] = True
            res = client.patch(f"/api/users/{uid}", json={"password": "Admin-reset-pass-88"})
            assert res.status_code == 200
        return hashed

    monkeypatch.setattr(auth.sec, "needs_rehash", lambda _h, _n: True)
    monkeypatch.setattr(auth.sec, "hash_password", hash_with_concurrent_admin_reset)
    _, r = login(app, "t_s02_rehash", "Initial-pass-1234")
    assert fired["done"] is True
    assert r.status_code == 401 and r.json()["code"] == "INVALID_CREDENTIALS"
    assert auth.COOKIE_NAME not in r.cookies and "access_token" not in r.json()
    monkeypatch.setattr(auth.sec, "needs_rehash", lambda _h, _n: False)
    assert login(app, "t_s02_rehash", "Admin-reset-pass-88")[1].status_code == 200
    assert login(app, "t_s02_rehash", "Initial-pass-1234")[1].status_code == 401


def test_cli_password_reset_revokes_a_session_issued_while_it_was_hashing(app, client, monkeypatch):
    from app import cli

    client.post("/api/users", json={"username": "t_cli_race", "password": "Initial-pass-1234", "role": "viewer"})
    c, r = login(app, "t_cli_race", "Initial-pass-1234")
    real_hash, issued = auth.sec.hash_password, []

    def hash_during_a_password_change(password, log_n):
        monkeypatch.setattr(auth.sec, "hash_password", real_hash)
        out = c.post(
            "/api/auth/change-password",
            json={"current_password": "Initial-pass-1234", "new_password": "New-attacker-pass-9"},
            headers={"X-CSRF-Token": r.json()["csrf_token"]},
        )
        assert out.status_code == 200
        issued.append(out.json()["access_token"])
        return real_hash(password, log_n)

    monkeypatch.setenv("PLSD_NEW_PASSWORD", "Admin-reset-pass-88")
    monkeypatch.setattr(auth.sec, "hash_password", hash_during_a_password_change)
    assert cli.main(["set-password", "t_cli_race"]) == 0
    assert TestClient(app, headers={"Authorization": "Bearer " + issued[0]}).get("/api/auth/me").status_code == 401
    assert login(app, "t_cli_race", "Admin-reset-pass-88")[1].status_code == 200


def test_cli_error_for_a_duplicate_user_does_not_print_the_password_hash(app_ctx, monkeypatch, capsys):
    from app import cli

    monkeypatch.setenv("PLSD_NEW_PASSWORD", "Another-pass-1234")
    monkeypatch.setattr("sys.argv", ["cli", "create-user", "t_viewer"])
    assert cli.run() == 1
    err = capsys.readouterr().err
    assert "duplicate key" in err and "scrypt$" not in err


@pytest.mark.parametrize("n_concurrent", [14, 20, 50])
def test_concurrent_wrong_password_logins_never_deadlock_pool_or_drop_audit_rows(app, monkeypatch, n_concurrent):
    import concurrent.futures

    monkeypatch.setattr(auth._login_failures, "limit", 200)
    monkeypatch.setattr(auth._login_ip_failures, "limit", 200)
    auth._login_failures._hits.clear()
    auth._login_ip_failures._hits.clear()

    with SessionLocal() as db:
        auth.set_db_context(db, role="system")
        before = db.scalar(select(func.count()).select_from(m.AuditLogRow).where(m.AuditLogRow.action == "login", m.AuditLogRow.outcome == "failure"))

    def attempt(i):
        c = TestClient(app, raise_server_exceptions=False)
        t0 = time.monotonic()
        r = c.post("/api/auth/login", json={"username": f"h1_nobody_{n_concurrent}_{i}", "password": "wrong-password-123"})
        return r.status_code, time.monotonic() - t0

    t_start = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=n_concurrent) as ex:
        results = list(ex.map(attempt, range(n_concurrent)))
    elapsed = time.monotonic() - t_start

    statuses = [s for s, _ in results]
    assert statuses == [401] * n_concurrent, f"unexpected statuses: {set(statuses)}"
    assert elapsed < 15.0, f"{n_concurrent} concurrent failed logins took {elapsed:.2f}s"

    # Readiness probe must remain responsive right after burst.
    assert TestClient(app).get("/api/health/ready").status_code == 200

    with SessionLocal() as db:
        auth.set_db_context(db, role="system")
        after = db.scalar(select(func.count()).select_from(m.AuditLogRow).where(m.AuditLogRow.action == "login", m.AuditLogRow.outcome == "failure"))
    assert after - before == n_concurrent, f"expected {n_concurrent} persisted audit rows, got {after - before}"


def test_concurrent_forbidden_and_csrf_refusals_never_deadlock_pool_or_drop_audit_rows(app):
    import concurrent.futures

    vc, _ = login(app, "t_viewer")
    cookie_val = vc.cookies.get(auth.COOKIE_NAME)

    with SessionLocal() as db:
        auth.set_db_context(db, role="system")
        forb_before = db.scalar(select(func.count()).select_from(m.AuditLogRow).where(m.AuditLogRow.action == "forbidden", m.AuditLogRow.outcome == "denied"))
        csrf_before = db.scalar(
            select(func.count()).select_from(m.AuditLogRow).where(m.AuditLogRow.action == "csrf_rejected", m.AuditLogRow.outcome == "denied")
        )

    def hit_forbidden(_):
        c = TestClient(app, raise_server_exceptions=False, cookies={auth.COOKIE_NAME: cookie_val})
        return c.get("/api/users").status_code

    def hit_csrf(_):
        c = TestClient(app, raise_server_exceptions=False, cookies={auth.COOKIE_NAME: cookie_val})
        return c.post("/api/simulation/run", json={}).status_code

    t0 = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=30) as ex:
        forb_res = list(ex.map(hit_forbidden, range(30)))
    assert forb_res == [403] * 30
    assert time.monotonic() - t0 < 10.0

    t1 = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=20) as ex:
        csrf_res = list(ex.map(hit_csrf, range(20)))
    assert csrf_res == [403] * 20
    assert time.monotonic() - t1 < 10.0

    with SessionLocal() as db:
        auth.set_db_context(db, role="system")
        forb_after = db.scalar(select(func.count()).select_from(m.AuditLogRow).where(m.AuditLogRow.action == "forbidden", m.AuditLogRow.outcome == "denied"))
        csrf_after = db.scalar(
            select(func.count()).select_from(m.AuditLogRow).where(m.AuditLogRow.action == "csrf_rejected", m.AuditLogRow.outcome == "denied")
        )
    assert forb_after - forb_before == 30
    assert csrf_after - csrf_before == 20


def test_audit_write_failure_does_not_hide_original_auth_response(app, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("audit storage unavailable")

    monkeypatch.setattr(auth, "insert", boom)
    c, r = login(app, "t_viewer", "definitely-wrong-password")
    assert r.status_code == 401
    assert r.json()["code"] == "INVALID_CREDENTIALS"


def test_login_racing_admin_role_change_returns_401_not_403(app, client, monkeypatch):
    client.post("/api/users", json={"username": "t_l2_race", "password": "Initial-pass-1234", "role": "viewer"})
    real_verify = auth.sec.verify_password

    def verify_while_admin_demotes(pw, ph):
        monkeypatch.setattr(auth.sec, "verify_password", real_verify)
        with SessionLocal() as s2:
            auth.set_db_context(s2, role="system")
            u2 = s2.scalar(select(m.UserRow).where(m.UserRow.username == "t_l2_race"))
            u2.role = "operator"
            u2.token_version = m.UserRow.token_version + 1
            s2.commit()
        return real_verify(pw, ph)

    monkeypatch.setattr(auth.sec, "verify_password", verify_while_admin_demotes)
    _, r = login(app, "t_l2_race", "Initial-pass-1234")
    assert r.status_code == 401
    assert r.json()["code"] == "INVALID_CREDENTIALS"
    assert auth.COOKIE_NAME not in r.cookies


def test_scrypt_concurrency_is_bounded_during_concurrent_logins(app, monkeypatch):
    import concurrent.futures
    import hashlib
    import threading

    monkeypatch.setattr(auth._login_failures, "limit", 200)
    monkeypatch.setattr(auth._login_ip_failures, "limit", 200)
    auth._login_failures.reset()
    auth._login_ip_failures.reset()

    real_scrypt = hashlib.scrypt
    lock = threading.Lock()
    state = {"active": 0, "peak": 0}

    def counted_scrypt(*a, **k):
        with lock:
            state["active"] += 1
            if state["active"] > state["peak"]:
                state["peak"] = state["active"]
        try:
            time.sleep(0.03)
            return real_scrypt(*a, **k)
        finally:
            with lock:
                state["active"] -= 1

    monkeypatch.setattr(hashlib, "scrypt", counted_scrypt)

    def attempt(i):
        return (
            TestClient(app, raise_server_exceptions=False)
            .post("/api/auth/login", json={"username": f"h2_bound_{i}", "password": "wrong-password-123"})
            .status_code
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=14) as ex:
        statuses = list(ex.map(attempt, range(14)))
    assert statuses == [401] * 14
    assert 1 <= state["peak"] <= auth.sec.MAX_CONCURRENT_HASHES, f"peak concurrent scrypt {state['peak']} exceeded bound {auth.sec.MAX_CONCURRENT_HASHES}"


def test_concurrent_login_burst_respects_failure_limit_before_hashing(app, monkeypatch):
    import concurrent.futures
    import threading

    monkeypatch.setattr(auth._login_failures, "limit", 5)
    monkeypatch.setattr(auth._login_ip_failures, "limit", 50)
    auth._login_failures.reset()
    auth._login_ip_failures.reset()

    real_verify = auth.sec.verify_password
    real_burn = auth.sec.burn_password_check
    lock = threading.Lock()
    checks = {"n": 0}

    def slow_verify(pw, ph):
        with lock:
            checks["n"] += 1
        time.sleep(0.05)
        return real_verify(pw, ph)

    def slow_burn(pw, log_n):
        with lock:
            checks["n"] += 1
        time.sleep(0.05)
        return real_burn(pw, log_n)

    monkeypatch.setattr(auth.sec, "verify_password", slow_verify)
    monkeypatch.setattr(auth.sec, "burn_password_check", slow_burn)

    def attempt(_):
        return (
            TestClient(app, raise_server_exceptions=False).post("/api/auth/login", json={"username": "t_viewer", "password": "wrong-password-123"}).status_code
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=50) as ex:
        statuses = list(ex.map(attempt, range(50)))
    assert statuses.count(401) == 5
    assert all(s in (429, 503) for s in statuses if s != 401)
    assert checks["n"] == 5, f"expected exactly 5 password checks before lockout, got {checks['n']}"
    # Subsequent attempt after the 5 confirmed failures must return 429 lockout (not 503)
    follow_up = TestClient(app, raise_server_exceptions=False).post("/api/auth/login", json={"username": "t_viewer", "password": TEST_PASSWORD})
    assert follow_up.status_code == 429 and follow_up.json()["code"] == "TOO_MANY_ATTEMPTS"
    assert auth._login_failures.inflight("testclient|t_viewer") == 0
    assert auth._login_ip_failures.inflight("testclient") == 0


def test_hash_capacity_error_returns_503_and_does_not_lock_out_user(app, monkeypatch):
    auth._login_failures.reset()
    auth._login_ip_failures.reset()

    def busy(*a, **k):
        raise auth.sec.HashCapacityError("busy")

    monkeypatch.setattr(auth.sec, "verify_password", busy)
    r = TestClient(app, raise_server_exceptions=False).post("/api/auth/login", json={"username": "t_viewer", "password": TEST_PASSWORD})
    assert r.status_code == 503
    assert r.json()["code"] == "AUTH_BUSY"
    assert r.headers.get("retry-after") == "1"
    assert auth._login_failures.count("testclient|t_viewer") == 0
    assert auth._login_ip_failures.count("testclient") == 0
    assert auth._login_failures.inflight("testclient|t_viewer") == 0
    assert auth._login_ip_failures.inflight("testclient") == 0


def test_concurrent_logins_during_password_rehash_all_succeed(app, client, monkeypatch):
    import concurrent.futures
    import threading

    client.post("/api/users", json={"username": "t_la_rehash", "password": "Initial-pass-1234", "role": "viewer"})
    with SessionLocal() as db:
        auth.set_db_context(db, role="system")
        u = db.scalar(select(m.UserRow).where(m.UserRow.username == "t_la_rehash"))
        u.password_hash = auth.sec.hash_password("Initial-pass-1234", 10)
        db.commit()

    real_hash = auth.sec.hash_password
    barrier = threading.Barrier(min(4, auth.sec.MAX_CONCURRENT_HASHES), timeout=5)

    def sync_rehash(pw, log_n):
        res = real_hash(pw, log_n)
        try:
            barrier.wait()
        except threading.BrokenBarrierError:
            pass
        return res

    # Force needs_rehash once per initial check so all 4 threads race to upgrade the stored hash
    seen = {"n": 0}
    seen_lock = threading.Lock()
    monkeypatch.setattr(auth.sec, "needs_rehash", lambda stored, log_n: True)
    monkeypatch.setattr(auth.sec, "hash_password", sync_rehash)
    monkeypatch.setattr(auth._login_failures, "limit", 50)
    monkeypatch.setattr(auth._login_ip_failures, "limit", 50)
    auth._login_failures.reset()
    auth._login_ip_failures.reset()

    def do_login(_):
        with seen_lock:
            seen["n"] += 1
        return (
            TestClient(app, raise_server_exceptions=False)
            .post("/api/auth/login", json={"username": "t_la_rehash", "password": "Initial-pass-1234"})
            .status_code
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        statuses = list(ex.map(do_login, range(4)))
    assert statuses == [200] * 4, f"expected all 4 concurrent rehash logins to succeed, got {statuses}"


def test_database_outage_during_login_does_not_lock_out_user_or_clear_real_failures(app, monkeypatch):
    from sqlalchemy.exc import OperationalError, TimeoutError as SATimeoutError

    auth._login_failures.reset()
    auth._login_ip_failures.reset()
    monkeypatch.setattr(auth._login_failures, "limit", 5)
    monkeypatch.setattr(auth._login_ip_failures, "limit", 20)

    real_set_ctx = auth.set_db_context

    def db_down(*a, **k):
        raise OperationalError("SELECT 1", {}, RuntimeError("connection refused"))

    def pool_busy(*a, **k):
        raise SATimeoutError("pool timeout")

    # 1. Five correct login attempts during DB outage -> 503 DB_UNAVAILABLE, zero penalty
    monkeypatch.setattr(auth, "set_db_context", db_down)
    for _ in range(5):
        r = TestClient(app, raise_server_exceptions=False).post("/api/auth/login", json={"username": "t_viewer", "password": TEST_PASSWORD})
        assert r.status_code == 503 and r.json()["code"] == "DB_UNAVAILABLE"
    assert auth._login_failures.count("testclient|t_viewer") == 0
    assert auth._login_ip_failures.count("testclient") == 0
    assert auth._login_failures.inflight("testclient|t_viewer") == 0
    assert auth._login_ip_failures.inflight("testclient") == 0

    # Pool timeout during login also releases slots without locking out
    monkeypatch.setattr(auth, "set_db_context", pool_busy)
    rp = TestClient(app, raise_server_exceptions=False).post("/api/auth/login", json={"username": "t_viewer", "password": TEST_PASSWORD})
    assert rp.status_code == 503 and rp.json()["code"] == "DB_UNAVAILABLE"

    # 2. Restore DB connectivity -> immediate legitimate login succeeds without waiting 15 minutes
    monkeypatch.setattr(auth, "set_db_context", real_set_ctx)
    ok = TestClient(app, raise_server_exceptions=False).post("/api/auth/login", json={"username": "t_viewer", "password": TEST_PASSWORD})
    assert ok.status_code == 200

    # 3. Real failure count is preserved across an outage (3 wrong -> 5 outage -> still 2 remaining)
    for _ in range(3):
        assert (
            TestClient(app, raise_server_exceptions=False).post("/api/auth/login", json={"username": "t_viewer", "password": "wrong-password-123"}).status_code
            == 401
        )
    assert auth._login_failures.count("testclient|t_viewer") == 3

    monkeypatch.setattr(auth, "set_db_context", db_down)
    for _ in range(5):
        assert (
            TestClient(app, raise_server_exceptions=False).post("/api/auth/login", json={"username": "t_viewer", "password": TEST_PASSWORD}).status_code == 503
        )
    assert auth._login_failures.count("testclient|t_viewer") == 3

    monkeypatch.setattr(auth, "set_db_context", real_set_ctx)
    for _ in range(2):
        assert (
            TestClient(app, raise_server_exceptions=False).post("/api/auth/login", json={"username": "t_viewer", "password": "wrong-password-123"}).status_code
            == 401
        )
    locked = TestClient(app, raise_server_exceptions=False).post("/api/auth/login", json={"username": "t_viewer", "password": TEST_PASSWORD})
    assert locked.status_code == 429 and locked.json()["code"] == "TOO_MANY_ATTEMPTS"


def test_concurrent_outage_and_recovery_requests_leave_no_stuck_inflight_slots(app, monkeypatch):
    import concurrent.futures
    import threading
    from sqlalchemy.exc import OperationalError

    auth._login_failures.reset()
    auth._login_ip_failures.reset()
    monkeypatch.setattr(auth._login_failures, "limit", 5)
    monkeypatch.setattr(auth._login_ip_failures, "limit", 20)

    real_set_ctx = auth.set_db_context
    lock = threading.Lock()
    counter = {"n": 0}

    def flaky_ctx(*a, **k):
        with lock:
            counter["n"] += 1
            cur = counter["n"]
        if cur % 2 == 1:
            raise OperationalError("SELECT 1", {}, RuntimeError("transient outage"))
        return real_set_ctx(*a, **k)

    monkeypatch.setattr(auth, "set_db_context", flaky_ctx)

    def attempt(_):
        return TestClient(app, raise_server_exceptions=False).post("/api/auth/login", json={"username": "t_viewer", "password": TEST_PASSWORD}).status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        statuses = list(ex.map(attempt, range(10)))
    assert all(s in (200, 503) for s in statuses), f"unexpected statuses during outage/recovery: {statuses}"
    assert auth._login_failures.inflight("testclient|t_viewer") == 0
    assert auth._login_ip_failures.inflight("testclient") == 0
    assert auth._login_failures.count("testclient|t_viewer") == 0


def test_concurrent_legitimate_logins_return_503_busy_not_429_false_lockout(app, client, monkeypatch):
    import concurrent.futures
    import threading

    auth._login_failures.reset()
    auth._login_ip_failures.reset()
    monkeypatch.setattr(auth._login_failures, "limit", 5)
    monkeypatch.setattr(auth._login_ip_failures, "limit", 20)

    for i in range(30):
        r = client.post("/api/users", json={"username": f"t_v24_u_{i:02d}", "password": TEST_PASSWORD, "role": "viewer"})
        assert r.status_code == 201

    real_verify = auth.sec.verify_password
    gate = threading.Event()
    entered = {"n": 0}
    elock = threading.Lock()

    def slow_verify(pw, ph):
        with elock:
            entered["n"] += 1
            if entered["n"] >= 20:
                gate.set()
        gate.wait(timeout=2.0)
        return real_verify(pw, ph)

    monkeypatch.setattr(auth.sec, "verify_password", slow_verify)

    def login_user(i):
        return (
            TestClient(app, raise_server_exceptions=False).post("/api/auth/login", json={"username": f"t_v24_u_{i:02d}", "password": TEST_PASSWORD}).status_code
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=30) as ex:
        statuses = list(ex.map(login_user, range(30)))
    assert 429 not in statuses, f"legitimate concurrent users hit false 429 lockout: {statuses}"
    assert statuses.count(200) >= 20
    # Immediately retry any 503 AUTH_BUSY users -> all succeed cleanly with 200
    monkeypatch.setattr(auth.sec, "verify_password", real_verify)
    retry_codes = [login_user(i) for i, s in enumerate(statuses) if s == 503]
    assert retry_codes == [200] * len(retry_codes)


def _login_audit_rows(outcome):
    with SessionLocal() as db:
        auth.set_db_context(db, role="system")
        return db.scalar(select(func.count()).select_from(m.AuditLogRow).where(m.AuditLogRow.action == "login", m.AuditLogRow.outcome == outcome))


def test_startup_login_limits_follow_configuration():
    # A fresh interpreter: the other tests replace the limiters the server builds when app.auth is imported.
    code = "from app import auth as a; print(a._login_failures.limit, a._login_ip_failures.limit, a._login_failures.window, a._login_ip_failures.window)"
    r = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(auth.__file__).parents[1],
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "LOGIN_MAX_FAILURES": "3", "LOGIN_WINDOW_SECONDS": "60"},
    )
    assert r.returncode == 0, r.stderr
    assert [float(x) for x in r.stdout.split()] == [3, 12, 60, 60]  # per-IP limit is 4x the per-user limit


def test_per_ip_login_failure_limit_below_at_above_and_audit(app, client):
    auth.configure_limiters(2, 900)  # per-user=2, per-IP=8
    try:
        fail_before, deny_before = _login_audit_rows("failure"), _login_audit_rows("denied")

        # Below-limit (1..7) and at-limit (8): each uses a distinct user so per-user limit (2) is never hit
        for i in range(7):
            r = TestClient(app, raise_server_exceptions=False).post("/api/auth/login", json={"username": f"ip_below_{i}", "password": "wrong-password-123"})
            assert r.status_code == 401
        assert auth._login_ip_failures.count("testclient") == 7

        # A successful login must not clear the IP counter, or one valid account would allow unlimited password spraying
        assert login(app)[1].status_code == 200
        assert auth._login_ip_failures.count("testclient") == 7

        r8 = TestClient(app, raise_server_exceptions=False).post("/api/auth/login", json={"username": "ip_at_limit", "password": "wrong-password-123"})
        assert r8.status_code == 401
        assert auth._login_ip_failures.count("testclient") == 8

        # Above-limit: brand-new username and valid user with correct password are both blocked with 429
        r9 = TestClient(app, raise_server_exceptions=False).post("/api/auth/login", json={"username": "ip_over_limit_new", "password": "wrong-password-123"})
        assert r9.status_code == 429 and r9.json()["code"] == "TOO_MANY_ATTEMPTS" and "retry-after" in r9.headers
        r_valid = TestClient(app, raise_server_exceptions=False).post("/api/auth/login", json={"username": "t_viewer", "password": TEST_PASSWORD})
        assert r_valid.status_code == 429 and r_valid.json()["code"] == "TOO_MANY_ATTEMPTS"
        assert auth._login_failures.inflight("testclient|t_viewer") == 0  # an IP refusal gives the user's slot back

        assert _login_audit_rows("failure") - fail_before == 8
        assert _login_audit_rows("denied") - deny_before == 2
    finally:
        auth.configure_limiters(config.settings.login_max_failures, config.settings.login_window_seconds)


def test_per_ip_limit_concurrent_and_distributed_clients(app, monkeypatch):
    import concurrent.futures
    import threading
    from dataclasses import replace

    auth.configure_limiters(2, 900)  # per-user=2, per-IP=8
    monkeypatch.setattr(config, "settings", replace(config.settings, trusted_proxy_hops=1))
    real_burn = auth.sec.burn_password_check
    lock = threading.Lock()
    checks, refused, all_refused = {"n": 0}, {"n": 0}, threading.Event()

    def slow_burn(pw, log_n):
        with lock:
            checks["n"] += 1
        all_refused.wait(timeout=5)  # hold the 8 accepted guesses until the other 8 have been refused
        return real_burn(pw, log_n)

    monkeypatch.setattr(auth.sec, "burn_password_check", slow_burn)
    try:

        def attack(i):
            status = (
                TestClient(app, raise_server_exceptions=False)
                .post(
                    "/api/auth/login",
                    json={"username": f"dist_spray_{i}", "password": "wrong-password-123"},
                    headers={"X-Forwarded-For": "198.51.100.10"},
                )
                .status_code
            )
            if status != 401:
                with lock:
                    refused["n"] += 1
                    if refused["n"] == 8:
                        all_refused.set()
            return status

        deny_before = _login_audit_rows("denied")
        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
            statuses = list(ex.map(attack, range(16)))
        assert sorted(statuses) == [401] * 8 + [503] * 8
        assert checks["n"] == 8
        assert _login_audit_rows("denied") - deny_before == 8  # busy refusals are audited too

        # Spoofed left-side X-Forwarded-For from the locked IP is still blocked with 429
        spoofed = TestClient(app, raise_server_exceptions=False).post(
            "/api/auth/login",
            json={"username": "t_viewer", "password": TEST_PASSWORD},
            headers={"X-Forwarded-For": "10.0.0.99, 198.51.100.10"},
        )
        assert spoofed.status_code == 429 and spoofed.json()["code"] == "TOO_MANY_ATTEMPTS"

        # Separate real client IP is unaffected and logs in cleanly
        other_ip = TestClient(app, raise_server_exceptions=False).post(
            "/api/auth/login",
            json={"username": "t_viewer", "password": TEST_PASSWORD},
            headers={"X-Forwarded-For": "198.51.100.20"},
        )
        assert other_ip.status_code == 200
        assert auth._login_ip_failures.inflight("198.51.100.10") == 0
        assert auth._login_ip_failures.inflight("198.51.100.20") == 0
    finally:
        auth.configure_limiters(config.settings.login_max_failures, config.settings.login_window_seconds)


def test_production_config_cannot_disable_login_or_ip_rate_limit():
    base = {
        "APP_ENV": "production",
        "DATABASE_URL": "postgresql+psycopg://svc:Zk7!pQ2vL9xTn4Rw@db:5432/logistics",
        "JWT_SECRET": "k3J9-vB2mQx7LpZ4tR8nW1yH6cF0dS5aG-uE",
        "CORS_ORIGINS": "https://logistics.example.org",
    }
    for bad_max in ("0", "-1", "101", "off", "none"):
        with pytest.raises(config.ConfigError, match="LOGIN_MAX_FAILURES"):
            config.load({**base, "LOGIN_MAX_FAILURES": bad_max})
    for bad_win in ("0", "-5", "9", "86401"):
        with pytest.raises(config.ConfigError, match="LOGIN_WINDOW_SECONDS"):
            config.load({**base, "LOGIN_WINDOW_SECONDS": bad_win})

    # Even if a limiter object is constructed with limit=0, it fails closed rather than disabling protection
    closed = sec.SlidingWindowLimiter(0, 60)
    assert closed.acquire("198.51.100.5")[0] == "locked"


def test_cli_warns_when_allow_db_sslmode_require_enabled_in_production(monkeypatch, capsys):
    from dataclasses import replace
    from app import cli

    monkeypatch.setattr(config, "settings", replace(config.settings, app_env="production", allow_db_sslmode_require=True))
    assert cli.main(["check-config"]) == 0
    err = capsys.readouterr().err
    assert "WARNING: ALLOW_DB_SSLMODE_REQUIRE=1" in err


def test_change_password_cannot_be_used_to_guess_the_current_password(app, client):
    """A stolen session must not get unlimited guesses at the current password, and the lock must not block signing in elsewhere."""
    assert client.post("/api/users", json={"username": "t_pwguess", "password": "Initial-pass-1234", "role": "viewer"}).status_code == 201
    c, r = login(app, "t_pwguess", "Initial-pass-1234")
    h = {"X-CSRF-Token": r.json()["csrf_token"]}

    def change(current):
        return c.post("/api/auth/change-password", json={"current_password": current, "new_password": "New-pass-98765"}, headers=h)

    assert [change(f"guess-{i}").status_code for i in range(5)] == [403] * 5
    locked = change("Initial-pass-1234")  # even the right password is refused while locked
    assert locked.status_code == 429 and locked.json()["code"] == "TOO_MANY_ATTEMPTS" and int(locked.headers["Retry-After"]) > 0
    assert login(app, "t_pwguess", "Initial-pass-1234")[1].status_code == 200


def test_change_password_limiter_isolated_from_login_flood(app, client, monkeypatch):
    """R-03: flooding /api/auth/login with unique usernames cannot evict an active change-password lock."""
    from app import security as sec

    monkeypatch.setattr(auth, "_login_failures", sec.SlidingWindowLimiter(5, 900, max_keys=20))
    monkeypatch.setattr(auth, "_change_pw_failures", sec.SlidingWindowLimiter(5, 900, max_keys=20))
    assert client.post("/api/users", json={"username": "t_pwisol", "password": "Initial-pass-1234", "role": "viewer"}).status_code == 201
    c, r = login(app, "t_pwisol", "Initial-pass-1234")
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    for i in range(5):
        assert c.post("/api/auth/change-password", json={"current_password": f"wrong-{i}", "new_password": "New-pass-98765"}, headers=h).status_code == 403
    # Flood the login limiter past max_keys
    for i in range(40):
        auth._login_failures.acquire(f"10.0.0.{i}|ghost{i}")
        auth._login_failures.commit_failure(f"10.0.0.{i}|ghost{i}")
    locked = c.post("/api/auth/change-password", json={"current_password": "Initial-pass-1234", "new_password": "New-pass-98765"}, headers=h)
    assert locked.status_code == 429 and locked.json()["code"] == "TOO_MANY_ATTEMPTS"


def test_change_password_releases_inflight_on_exceptions_and_policy_errors(app, client, monkeypatch):
    """R-03: HashCapacityError and weak new-password rejections release the in-flight slot without burning attempts."""
    from app import security as sec

    assert client.post("/api/users", json={"username": "t_pwrel", "password": "Initial-pass-1234", "role": "viewer"}).status_code == 201
    c, r = login(app, "t_pwrel", "Initial-pass-1234")
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    key = f"change-password|{r.json()['user']['id']}"
    real_verify = sec.verify_password
    monkeypatch.setattr(sec, "verify_password", lambda *_a, **_kw: (_ for _ in ()).throw(sec.HashCapacityError("busy")))
    resp = c.post("/api/auth/change-password", json={"current_password": "Initial-pass-1234", "new_password": "New-pass-98765"}, headers=h)
    assert resp.status_code == 503 and resp.json()["code"] == "AUTH_BUSY"
    assert auth._change_pw_failures.inflight(key) == 0
    assert auth._change_pw_failures.count(key) == 0
    monkeypatch.setattr(sec, "verify_password", real_verify)
    # Six consecutive valid current passwords with weak new passwords must all return 422 (never 429 or 503)
    codes = [
        c.post("/api/auth/change-password", json={"current_password": "Initial-pass-1234", "new_password": "short"}, headers=h).status_code for _ in range(6)
    ]
    assert codes == [422] * 6
    assert auth._change_pw_failures.inflight(key) == 0


def test_change_password_concurrent_burst_is_bounded(app, client, monkeypatch):
    """R-03: simultaneous change-password calls cannot bypass the 5-attempt budget."""
    import concurrent.futures
    import threading
    from app import security as sec

    assert client.post("/api/users", json={"username": "t_pwconc", "password": "Initial-pass-1234", "role": "viewer"}).status_code == 201
    c, r = login(app, "t_pwconc", "Initial-pass-1234")
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    entered = 0
    lock = threading.Lock()
    gate = threading.Barrier(5, timeout=5)

    def slow_verify(_pw, _stored):
        nonlocal entered
        with lock:
            entered += 1
        try:
            gate.wait()
        except threading.BrokenBarrierError:
            pass
        return False

    monkeypatch.setattr(sec, "verify_password", slow_verify)

    def call(i):
        return c.post("/api/auth/change-password", json={"current_password": f"bad-{i}", "new_password": "New-pass-98765"}, headers=h).status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        statuses = list(ex.map(call, range(10)))
    assert entered == 5
    assert statuses.count(403) == 5 and all(s in (429, 503) for s in statuses if s != 403)


def test_a_browser_sign_in_does_not_hand_the_token_to_page_scripts(anon_client):
    body = {"username": "t_operator", "password": TEST_PASSWORD}
    web = anon_client.post("/api/auth/login", json=body, headers={"Origin": "https://example.test"})
    assert web.status_code == 200, web.text
    assert auth.COOKIE_NAME in web.cookies and web.cookies[auth.COOKIE_NAME] not in web.text and "access_token" not in web.json()
    anon_client.cookies.clear()
    assert anon_client.post("/api/auth/login", json=body).json()["access_token"]
    anon_client.cookies.clear()
