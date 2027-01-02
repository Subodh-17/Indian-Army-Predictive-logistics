from __future__ import annotations

import logging
import re
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from psycopg import errors as pg_errors
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError, InterfaceError, OperationalError, TimeoutError as SATimeoutError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import auth, bootstrap, buildinfo, config, migrate, repository as repo
from .database import get_db
from .errors import NotReadyError
from .observability import configure_logging, metrics, request_id_var, scrub
from .routers import decision, forecast, gis, inventory, iot, ml, simulation
from .security import HashCapacityError, SlidingWindowLimiter
from .services import model_service as ms
from .services.domain import T0

configure_logging(config.settings.log_level, config.settings.log_json)
log = logging.getLogger("logistics")
_REQ_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_rate = SlidingWindowLimiter(config.settings.rate_limit_per_minute, 60)
_rate_write = SlidingWindowLimiter(config.settings.rate_limit_write_per_minute, 60)
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",  # no-referrer breaks OSM tile CDN (403): browser must send origin as Referer
    "Permissions-Policy": "geolocation=(), camera=(), microphone=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = config.settings
    log.info("starting: env=%s database=%s docs=%s cookie_secure=%s", s.app_env, config.database_target(s.database_url), s.enable_api_docs, s.cookie_secure)
    if s.jwt_secret_is_ephemeral:
        log.warning("JWT_SECRET not set: using a random per-process secret (sessions end when the process restarts). Acceptable for development only.")
    if s.is_production and s.allow_db_sslmode_require:
        log.warning("ALLOW_DB_SSLMODE_REQUIRE=1 is enabled: database TLS server certificate verification is bypassed; migrate to sslmode=verify-full.")
    try:
        log.info("bootstrap: %s", bootstrap.initialise())
    except Exception as e:  # noqa: BLE001  - keep the API up so /api/health can report the problem
        next_wait = bootstrap.AUTH_RETRY_INTERVAL_SECONDS if bootstrap.is_auth_or_breaker_error(e) else bootstrap.RETRY_INTERVAL_SECONDS
        log.error("bootstrap failed: %s - retrying in the background (initial backoff %ss)", scrub(str(e)), next_wait)
        with bootstrap._state_lock:
            bootstrap._state["last_error"] = type(e).__name__
        bootstrap.start_background_retry(initial_delay=next_wait)
    yield


app = FastAPI(
    title="Predictive Logistics & Forward Supply Chain",
    description=config.DATA_NOTICE + " All telemetry is simulated.",
    version="8.0.0",
    lifespan=lifespan,
    docs_url="/docs" if config.settings.enable_api_docs else None,
    redoc_url=None,
    openapi_url="/openapi.json" if config.settings.enable_api_docs else None,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Request-ID"],
    max_age=600,
)


def _error(status: int, code: str, detail, headers: dict | None = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"code": code, "detail": detail}, headers=headers)


@app.middleware("http")
async def request_pipeline(request: Request, call_next):
    """Request id -> rate limit -> handler -> security headers -> one access-log line. Unhandled errors become a generic 500 with a reference."""
    rid = request.headers.get("x-request-id", "")
    rid = rid if _REQ_ID.match(rid) else uuid.uuid4().hex[:16]
    request_id_var.set(rid)
    request.state.request_id = rid
    path, started = request.url.path, time.perf_counter()
    response = None
    if path.startswith("/api/") and not path.startswith("/api/health") and request.method != "OPTIONS":
        ip = auth.get_client_ip(request)
        ok, wait = _rate.hit(ip)
        if ok and request.method not in ("GET", "HEAD"):
            ok, wait = _rate_write.hit(ip)
        if not ok:
            metrics.inc("rate_limited")
            response = _error(429, "RATE_LIMITED", "Too many requests. Slow down and retry shortly.", {"Retry-After": str(wait)})
    if response is None:
        try:
            response = await call_next(request)
        except Exception:  # noqa: BLE001
            metrics.inc("unhandled_errors")
            log.exception("unhandled error on %s %s", request.method, path)
            response = _error(500, "INTERNAL_ERROR", f"Unexpected server error. Quote reference {rid} when reporting it.")
    for k, v in SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    if path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    if config.settings.is_production and config.settings.cookie_secure:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    response.headers["X-Request-ID"] = rid
    p = getattr(request.state, "principal", None)
    level = logging.ERROR if response.status_code >= 500 else logging.INFO
    if not (path == "/api/health/live" and response.status_code < 400):  # probes would drown the log
        log.log(
            level,
            "%s %s -> %s",
            request.method,
            path,
            response.status_code,
            extra={"status": response.status_code, "duration_ms": round((time.perf_counter() - started) * 1000, 1), "user": p.username if p else None},
        )
    return response


# ---------------------------------------------------------------------------------------------------------- error handlers
@app.exception_handler(StarletteHTTPException)
async def http_error(_: Request, exc: StarletteHTTPException):
    d = exc.detail
    if isinstance(d, dict) and "code" in d:
        return _error(exc.status_code, d["code"], d.get("detail", ""), dict(exc.headers or {}))
    return _error(exc.status_code, f"HTTP_{exc.status_code}", d, dict(exc.headers or {}))


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    # the default handler echoes the submitted value, which could be a password: return location and message only
    items = [{"loc": [str(x) for x in e.get("loc", ())], "msg": e.get("msg", "invalid value"), "type": e.get("type", "value_error")} for e in exc.errors()]
    return _error(422, "VALIDATION_ERROR", items)


@app.exception_handler(DataError)
async def bad_data(_: Request, exc: Exception):
    # a value the database cannot store (e.g. a NUL byte): the caller's input is at fault, the database is fine
    metrics.inc("invalid_input_rejected_by_database")
    return _error(422, "INVALID_INPUT", "A submitted value cannot be processed.")


def _reference(request: Request) -> str:
    return getattr(request.state, "request_id", "") or request_id_var.get("")


def classify_db_error(exc: DBAPIError) -> tuple[int, str, str]:
    """Map a database exception to (HTTP status, code, safe message). Only connection-class failures are reported as an outage (F-05)."""
    if isinstance(exc, (OperationalError, InterfaceError)) or getattr(exc, "connection_invalidated", False):
        return 503, "DB_UNAVAILABLE", "Database unavailable. Check that PostgreSQL/PostGIS is running."
    if isinstance(exc, IntegrityError):
        return 409, "CONFLICT", "The change conflicts with the current data (it may already exist or have changed). Reload and try again."
    if isinstance(exc.orig, pg_errors.InsufficientPrivilege):
        return 403, "FORBIDDEN", "The database refused this operation for your role."
    return 500, "INTERNAL_ERROR", "Unexpected database error."


@app.exception_handler(DBAPIError)
async def db_error(request: Request, exc: DBAPIError):
    status, code, message = classify_db_error(exc)
    first_line = scrub(str(exc).splitlines()[0] if str(exc) else type(exc).__name__)
    metrics.inc({503: "database_errors", 409: "database_conflicts", 403: "database_permission_denied"}.get(status, "database_errors_other"))
    if status == 409:
        log.warning("database conflict: %s", first_line)
    else:
        log.error("database error (%s): %s", code, first_line)
    if status >= 500 and code == "INTERNAL_ERROR":
        message = f"{message} Quote reference {_reference(request)} when reporting it."
    return _error(status, code, message)


@app.exception_handler(SATimeoutError)
async def db_pool_timeout(request: Request, exc: SATimeoutError):
    metrics.inc("database_errors")
    log.error("database pool timeout: %s", type(exc).__name__)
    return _error(503, "DB_UNAVAILABLE", "Database connection pool is busy. Retry shortly.")


@app.exception_handler(HashCapacityError)
async def hash_capacity_error(_: Request, exc: HashCapacityError):
    metrics.inc("auth_busy")
    log.warning("password hashing capacity exhausted")
    return _error(503, "AUTH_BUSY", "Authentication service is busy. Retry shortly.", {"Retry-After": "1"})


@app.exception_handler(NotReadyError)
async def not_ready(_: Request, exc: NotReadyError):
    metrics.inc("not_ready_errors")
    log.error("service not ready: %s", scrub(str(exc)))
    return _error(503, "NOT_READY", "The service is not ready: initial data load or forecast generation has not completed. See the system status page.")


@app.exception_handler(RuntimeError)
async def runtime_error(request: Request, exc: RuntimeError):
    # a RuntimeError that is not NotReadyError is a defect, not an outage: report 500 so clients do not retry and on-call looks at the code
    metrics.inc("unhandled_errors")
    log.error("unexpected runtime error: %s", scrub(str(exc)))
    return _error(500, "INTERNAL_ERROR", f"Unexpected server error. Quote reference {_reference(request)} when reporting it.")


# ------------------------------------------------------------------------------------------------------------------ health
def _build() -> dict:
    """Which code is running (F-02/F-18). The commit id is public anyway (open repository); it lets the UI detect version skew."""
    return {"git_sha": buildinfo.GIT_SHA, "api_version": app.version}


def _model_component() -> dict:
    r = ms.resolve_forecast()
    f, ferr = ms.forecaster()
    s, serr = ms.shortage_model()
    if r.family == "machine_learning":
        fstatus = "trained_model_active"
    elif r.is_fallback:
        fstatus = "fallback_to_statistical"  # the trained model failed to load or run: visible degradation, never silent
    else:
        fstatus = "statistical_selected"  # statistical by configuration or because the trained model was not promoted
    return {
        "forecast_model": {"status": fstatus, "family": r.family},
        "shortage_model": {"status": "loaded" if s is not None else "unavailable"},
        "_detail": {
            "active_model_id": r.model_id,
            "fallback_reason": r.reason,
            "forecast_artefact_error": ms.safe_error(ferr),
            "shortage_artefact_error": ms.safe_error(serr),
        },
    }


@app.get("/api/health/live", tags=["health"])
@app.get("/health", tags=["health"])
async def live():
    """Liveness: the process is running and serving requests. Says nothing about the database or models."""
    return {"status": "ok"}


def _db_check(db: Session) -> tuple[bool, str | None]:
    try:
        db.execute(text("select 1"))
        return True, None
    except Exception as e:  # noqa: BLE001
        return False, type(e).__name__


@app.get("/api/health/ready", tags=["health"])
@app.get("/ready", tags=["health"])
def ready(db: Session = Depends(get_db)):
    """Readiness: the database answers and start-up (migrations, scenario data, forecasts) has completed."""
    ok, err = _db_check(db)
    state = {"database": ok, "startup_complete": bootstrap.is_ready()}
    return JSONResponse(
        status_code=200 if ok and bootstrap.is_ready() else 503, content={"status": "ready" if ok and bootstrap.is_ready() else "not_ready", **state}
    )


@app.get("/api/health", tags=["health"])
def health(db: Session = Depends(get_db), user: auth.Principal | None = Depends(auth.optional_principal)):
    """API / database / model status. Anonymous callers get statuses only; signed-in users also get versions and counts."""
    notice = {"data_notice": config.DATA_NOTICE, "simulated_iot": True, "scenario_now": T0.isoformat(), "build": _build()}
    ok, err = _db_check(db)
    models = _model_component()
    comps = {
        "api": {"status": "up"},
        "database": {"status": "up" if ok else "down"},
        "startup": {"status": "complete" if bootstrap.is_ready() else "pending"},
        "forecast_model": models["forecast_model"],
        "shortage_model": models["shortage_model"],
    }
    if not ok:
        return JSONResponse(
            status_code=503, content={"status": "degraded", "api": "up", "database": {"connected": False, "error": err}, "components": comps, **notice}
        )
    database: dict = {"connected": True}
    if user is not None:
        try:
            database.update(repo.health(db))
        except Exception as e:  # noqa: BLE001 - e.g. schema not migrated yet
            database["detail_error"] = type(e).__name__
    status_ok = bootstrap.is_ready()
    return JSONResponse(
        status_code=200 if status_ok else 503,
        content={"status": "ok" if status_ok else "degraded", "api": "up", "database": database, "components": comps, **notice},
    )


def _public_registry_status() -> dict:
    """Return model registry summary without internal SHA-256 artefact digests for unauthenticated callers."""
    reg = ms.registry_status()
    out = dict(reg)
    for key in ("demand_forecast", "shortage_risk"):
        section = dict(reg[key])
        if section.get("artefact") is not None:
            artefact = dict(section["artefact"])
            artefact.pop("sha256", None)
            section["artefact"] = artefact
        out[key] = section
    return out


@app.get("/api/health/detail", tags=["health"])
def health_detail(db: Session = Depends(get_db), p: auth.Principal | None = Depends(auth.optional_principal)):
    """Operational detail: public evaluator summary when anonymous; full counters, startup errors, schema version and digests when signed in."""
    ok, _err = _db_check(db)
    models = _model_component()
    snap = metrics.snapshot()
    if p is not None:
        startup = bootstrap.status_snapshot()
        startup_out = {
            "complete": startup["ready"],
            "attempts": startup["attempts"],
            "last_error": startup["last_error"],
            "last_success_at": None if not startup["last_success_at"] else ms._iso(startup["last_success_at"]),
        }
        operational = snap
        reg = ms.registry_status()
    else:
        startup_out = {"complete": bootstrap.is_ready(), "attempts": None, "last_error": None, "last_success_at": None}
        operational = {"counters": {}, "timestamps": {}, "uptime_seconds": snap["uptime_seconds"]}
        reg = _public_registry_status()
    out = {
        "environment": config.APP_ENV,
        "api_version": app.version,
        "build": _build(),
        "database": {"connected": ok, "schema_version": None},
        "startup": startup_out,
        "models": reg,
        "model_state": models["_detail"],
        "operational": operational,
    }
    if p is not None and p.can("admin"):
        out["database"]["target"] = config.database_target(config.DATABASE_URL)  # host and database name: administrators only
    if ok:
        try:
            if p is not None:
                out["database"]["schema_version"] = migrate.current_version_from_session(db)
                out["database"]["expected_schema_version"] = migrate.expected_version()
            out["data_freshness"] = repo.data_freshness(db)
            out["forecast_meta"] = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in repo.forecast_meta(db).items()}
        except Exception as e:  # noqa: BLE001
            out["data_freshness"] = {"error": type(e).__name__}
    return out


for r in (gis.router, inventory.router, forecast.router, decision.router, iot.router, simulation.router, ml.router):
    app.include_router(r)
app.include_router(auth.users_router, dependencies=[Depends(auth.admin)])
app.include_router(auth.router)
