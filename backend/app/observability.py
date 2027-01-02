"""Structured logging, request correlation and in-process operational counters.

* One JSON object per log line (or readable text when LOG_JSON=0) with a request id, so a user-visible error id can be matched to a log line.
* Anything that looks like a credential is masked before it is written (``security.redact`` for structured fields, a pattern filter for text).
* Counters are per process and reset on restart; they are exposed (to authenticated users only) through /api/health/detail.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import sys
import threading
import time
from datetime import datetime, timezone
from urllib.parse import quote, unquote

from .security import redact

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")
MAX_SCRUB_LEN = 65_536
_SECRET_IN_TEXT = re.compile(
    r"(?i)(password(?:[-_]?hash)?|passwd|current_password|new_password|secret|jwt_secret"
    r"|access[-_]?token|csrf[-_]?token|token|authorization|api[-_]?key)(\s*[=:]\s*)([^\s,;&\"']+)"
)
_AUTH_HEADER = re.compile(r"(?i)(authorization\s*[:=]\s*(?:bearer|basic)\s+)([^\s,;\"']+)")
_JSON_SECRET_PREFIX = re.compile(
    r"""(?i)(["'](?:password(?:[-_]?hash)?|passwd|current_password|new_password|secret|jwt_secret|access[-_]?token|csrf[-_]?token|token|api[-_]?key)["']\s*:\s*)(["'])"""
)
_SESSION_COOKIE = re.compile(r"(?i)(plsd_session\s*=\s*)([^\s;,&\"']+)")
_FAILING_ROW_PREFIX = re.compile(r"(?i)(failing row contains\s*\()")
_URL_CREDENTIALS = re.compile(r"(?i)(postgres(?:ql)?(?:\+\w+)?://[^:/@\s]+:)([^\s/?#]+)(@)")
_LIBPQ_PREFIX = re.compile(r"(?i)(invalid percent-encoded token:\s*)")
_RESERVED = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


def _scrub_json_secrets(text: str) -> str:
    """Linear-time O(n) redaction for quoted JSON/dict secret values (immune to ReDoS on backslashes/unclosed quotes)."""
    parts: list[str] = []
    pos = 0
    n = len(text)
    while pos < n:
        m = _JSON_SECRET_PREFIX.search(text, pos)
        if m is None:
            parts.append(text[pos:])
            break
        parts.append(text[pos : m.end()])
        quote_ch = m.group(2)
        i = m.end()
        closed = False
        while i < n:
            ch = text[i]
            if ch == "\\":
                i += 2
                continue
            if ch == quote_ch:
                closed = True
                i += 1
                break
            i += 1
        parts.append("***" + quote_ch if closed else "***")
        pos = i
    return "".join(parts)


def _raw_url_password(url: str) -> str | None:
    if "://" not in url:
        return None
    rest = url.split("://", 1)[1]
    authority = re.split(r"[/?#]", rest, maxsplit=1)[0]
    if "@" not in authority:
        return None
    userinfo = authority.rsplit("@", 1)[0]
    if ":" not in userinfo:
        return None
    return userinfo.split(":", 1)[1] or None


def _configured_db_secrets() -> tuple[str, ...]:
    cfg = sys.modules.get("app.config")
    if cfg is None:
        return ()
    urls: list[str] = []
    db_url = getattr(cfg, "DATABASE_URL", None)
    if isinstance(db_url, str) and db_url:
        urls.append(db_url)
    settings = getattr(cfg, "settings", None)
    if settings is not None:
        for attr in ("database_url", "migration_database_url"):
            val = getattr(settings, attr, None)
            if isinstance(val, str) and val:
                urls.append(val)
    secrets_out: set[str] = set()
    for url in urls:
        raw_pw = _raw_url_password(url)
        if not raw_pw:
            continue
        decoded = unquote(raw_pw)
        for candidate in (raw_pw, decoded, quote(decoded, safe="")):
            if len(candidate) >= 4:
                secrets_out.add(candidate)
    return tuple(sorted(secrets_out, key=len, reverse=True))


def _scrub_failing_rows(text: str) -> str:
    """Linear-time O(n) redaction for PostgreSQL 'failing row contains (...)' details (no O(n^2) on unclosed '(')."""
    parts: list[str] = []
    pos = 0
    n = len(text)
    while pos < n:
        m = _FAILING_ROW_PREFIX.search(text, pos)
        if m is None:
            parts.append(text[pos:])
            break
        parts.append(text[pos : m.end()])
        close = text.find(")", m.end())
        if close == -1:
            parts.append("***")
            break
        parts.append("***)")
        pos = close + 1
    return "".join(parts)


def _scrub_libpq_tokens(text: str) -> str:
    """Linear-time O(n) redaction for libpq 'invalid percent-encoded token: ...' errors."""
    parts: list[str] = []
    pos = 0
    n = len(text)
    while pos < n:
        m = _LIBPQ_PREFIX.search(text, pos)
        if m is None:
            parts.append(text[pos:])
            break
        parts.append(text[pos : m.end()])
        i = m.end()
        if i < n and text[i] in ('"', "'"):
            q = text[i]
            close = text.find(q, i + 1)
            if close == -1:
                parts.append('"***"')
                break
            parts.append('"***"')
            pos = close + 1
        else:
            j = i
            while j < n and text[j] not in " \t\r\n,;":
                j += 1
            parts.append('"***"')
            pos = j
    return "".join(parts)


def scrub(text: str) -> str:
    truncated = len(text) > MAX_SCRUB_LEN
    out = text[:MAX_SCRUB_LEN] if truncated else text
    out = _URL_CREDENTIALS.sub(r"\1***\3", out)
    out = _scrub_libpq_tokens(out)
    out = _AUTH_HEADER.sub(r"\1***", out)
    out = _scrub_json_secrets(out)
    out = _SESSION_COOKIE.sub(r"\1***", out)
    out = _scrub_failing_rows(out)
    out = _SECRET_IN_TEXT.sub(r"\1\2***", out)
    for secret in _configured_db_secrets():
        if secret in out:
            out = out.replace(secret, "***")
    if truncated:
        out += "...[truncated]"
    return out


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": scrub(record.getMessage()),
            "request_id": request_id_var.get(),
        }
        extra = {k: v for k, v in record.__dict__.items() if k not in _RESERVED and not k.startswith("_")}
        if extra:
            out.update(redact(extra))
        if record.exc_info:
            out["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
            out["exc"] = scrub(self.formatException(record.exc_info))
        return json.dumps(out, default=str, ensure_ascii=False)


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        record.msg, record.args = scrub(record.getMessage()), ()
        base = f"%(asctime)s %(levelname)s [{request_id_var.get()}] %(name)s: %(message)s"
        return scrub(logging.Formatter(base).format(record))


def configure_logging(level: str = "INFO", as_json: bool = True) -> None:
    root = logging.getLogger()
    for h in list(root.handlers):
        if getattr(h, "_plsd", False):
            root.removeHandler(h)
    h = logging.StreamHandler()
    h._plsd = True  # type: ignore[attr-defined]
    h.setFormatter(JsonFormatter() if as_json else TextFormatter())
    root.addHandler(h)
    root.setLevel(level)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)  # request logging is done (once, with the request id) by our middleware


class Counters:
    """Small thread-safe counter set plus a few timestamps."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.started_at = time.time()
        self.c: dict[str, int] = {}
        self.t: dict[str, float] = {}

    def inc(self, name: str, n: int = 1) -> None:
        with self._lock:
            self.c[name] = self.c.get(name, 0) + n

    def stamp(self, name: str) -> None:
        with self._lock:
            self.t[name] = time.time()

    def snapshot(self) -> dict:
        with self._lock:
            iso = lambda v: datetime.fromtimestamp(v, timezone.utc).isoformat(timespec="seconds")
            return {
                "counters": dict(sorted(self.c.items())),
                "timestamps": {k: iso(v) for k, v in sorted(self.t.items())},
                "process_started_at": iso(self.started_at),
                "uptime_seconds": int(time.time() - self.started_at),
            }


metrics = Counters()
