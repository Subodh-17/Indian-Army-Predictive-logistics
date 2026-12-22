from __future__ import annotations

import re
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from . import config

CONNECT_TIMEOUT_SECONDS = 5              # per address: psycopg tries every address the host name resolves to
POOL_TIMEOUT_SECONDS = 10                # fail busy/silent-pooler checkouts faster so worker threads are freed (M-D)
TCP_USER_TIMEOUT_MS = 15_000             # drop open connections whose network path stops acknowledging packets (M-3)
KEEPALIVES_IDLE_SECONDS = 15
KEEPALIVES_INTERVAL_SECONDS = 5
KEEPALIVES_COUNT = 3
engine = create_engine(config.DATABASE_URL, pool_pre_ping=True, pool_size=5, max_overflow=5,
                       pool_timeout=POOL_TIMEOUT_SECONDS,
                       hide_parameters=True,      # error text is logged and printed, and parameters include password hashes
                       connect_args={
                           "connect_timeout": CONNECT_TIMEOUT_SECONDS,
                           "keepalives": 1,
                           "keepalives_idle": KEEPALIVES_IDLE_SECONDS,
                           "keepalives_interval": KEEPALIVES_INTERVAL_SECONDS,
                           "keepalives_count": KEEPALIVES_COUNT,
                           "tcp_user_timeout": TCP_USER_TIMEOUT_MS,
                           "options": "-c statement_timeout=30000 -c idle_in_transaction_session_timeout=60000",
                       })
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

AUTH_RETRY_INTERVAL_SECONDS = 180.0      # longer than Supavisor's two-minute block, which every further attempt extends
LOGIN_WAIT_SECONDS = 10.0                # longest wait for another caller's login
_AUTH_SQLSTATES = frozenset({"28P01", "28000"})
# psycopg leaves sqlstate empty when the connection itself is refused, so the server's message is the only evidence
_AUTH_ERROR = re.compile(
    r'password authentication failed|is not permitted to log in|FATAL:\s+role "[^"]*" does not exist|no pg_hba\.conf entry'
    r"|tenant or user not found|tenant/user \S+ not found|ecircuitbreaker|circuit breaker|too many authentication failures"
    r"|new connections are temporarily blocked"
    # Supavisor codes; other EAUTHQUERY errors are short database or network problems and must not start the back-off
    r"|\(EAUTHQUERY\) (?:user not found|unsupported or invalid secret)|\((?:EINVALIDUSERINFO|ENOIDENTIFIER|EADDRNOTALLOWED|ESSLREQUIRED)\)", re.I)
_STALE_POOLER_SECRET = "recently changed. Retry the connection"      # Supavisor's hint: it checked the login against an old cached password
_login_lock = threading.Lock()           # held during a login, so a burst of requests cannot send several bad ones
_blocked_until = 0.0                     # time.monotonic(); 0 = no login was refused since the last success


def is_auth_or_breaker_error(exc: BaseException) -> bool:
    """Detect PostgreSQL auth/pooler circuit-breaker failures so retries do not keep tripping pooler lockouts."""
    seen: set[int] = set()
    stack: list[BaseException] = [exc]
    while stack:
        cur = stack.pop()
        if id(cur) in seen:
            continue
        seen.add(id(cur))
        if getattr(cur, "sqlstate", None) in _AUTH_SQLSTATES or _AUTH_ERROR.search(str(cur)):
            return True
        for nxt in (getattr(cur, "orig", None), cur.__cause__, cur.__context__):
            if isinstance(nxt, BaseException) and id(nxt) not in seen:
                stack.append(nxt)
    return False


@event.listens_for(engine, "do_connect")
def guarded_connect(dialect, conn_rec, cargs, cparams):
    """Log in one caller at a time; after a refused login, fail new connections locally until the back-off ends."""
    global _blocked_until
    # after a refusal only one caller tests the login and the rest fail at once: waiting here would fill the pool and stall its queue
    if not _login_lock.acquire(timeout=0 if _blocked_until else LOGIN_WAIT_SECONDS):
        raise psycopg.OperationalError("still waiting for another database login")
    try:
        remaining = _blocked_until - time.monotonic()
        if remaining > 0:
            raise psycopg.OperationalError(f"database login was refused; new connections are temporarily blocked for {remaining:.0f}s")
        try:
            try:
                conn = dialect.connect(*cargs, **cparams)
            except psycopg.OperationalError as e:
                if _STALE_POOLER_SECRET not in str(e):
                    raise
                conn = dialect.connect(*cargs, **cparams)
        except Exception as e:
            if is_auth_or_breaker_error(e):
                _blocked_until = time.monotonic() + AUTH_RETRY_INTERVAL_SECONDS
            raise
        _blocked_until = 0.0
        return conn
    finally:
        _login_lock.release()


VALID_DB_ROLES = frozenset({"evaluator", "auth_lookup", "token_verify", "viewer", "operator", "admin", "system"})


def _apply_rls_context(conn, ctx: dict[str, str]) -> None:
    conn.execute(
        text(
            "SELECT pg_catalog.set_config('app.actor_role', :role, true), "
            "pg_catalog.set_config('app.actor_id', :actor_id, true), "
            "pg_catalog.set_config('app.auth_username', :auth_username, true)"
        ),
        ctx,
    )


@event.listens_for(Session, "after_begin")
def _apply_session_rls_context(session: Session, transaction, connection) -> None:
    ctx = session.info.get("rls_ctx")
    if ctx:
        _apply_rls_context(connection, ctx)


def set_db_context(
    db: Session,
    *,
    role: str,
    actor_id: int | None = None,
    auth_username: str | None = None,
) -> None:
    """Bind transaction-local PostgreSQL RLS context to the session and active transaction."""
    if role not in VALID_DB_ROLES:
        raise ValueError(f"Invalid DB RLS role: {role!r}")
    ctx = {
        "role": role,
        "actor_id": "" if actor_id is None else str(int(actor_id)),
        "auth_username": "" if auth_username is None else auth_username,
    }
    db.info["rls_ctx"] = ctx
    if db.in_transaction():
        _apply_rls_context(db.connection(), ctx)


@contextmanager
def system_session(bind_factory=None) -> Iterator[Session]:
    """Open a session scoped as `system` for startup bootstrap and operator CLI commands."""
    factory = bind_factory or SessionLocal
    db: Session = factory()
    set_db_context(db, role="system")
    try:
        yield db
    finally:
        db.close()


def get_db():
    db: Session = SessionLocal()
    set_db_context(db, role="evaluator")
    try:
        yield db
    finally:
        db.close()
