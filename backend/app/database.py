from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from . import config

engine = create_engine(config.DATABASE_URL, pool_pre_ping=True, pool_size=5, max_overflow=5,
                       connect_args={"options": "-c statement_timeout=30000 -c idle_in_transaction_session_timeout=60000"})
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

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
