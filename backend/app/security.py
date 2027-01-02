"""Security primitives (no framework or database imports, so they are unit-testable in isolation).

* Passwords: scrypt (hashlib, no extra dependency) with a per-user random salt; parameters are stored in the hash string so
  they can be raised later and old hashes are transparently re-hashed on the next successful login.
* Tokens: HS256 JWT (PyJWT) with exp / iat / nbf / iss / aud / jti / token-version claims; every claim is verified on decode.
* CSRF: a token derived from the session's ``jti`` with HMAC-SHA-256. It is only required for browser (cookie) sessions.
* Rate limiting: in-memory sliding window. It is per process: behind several workers or replicas, enforce limits at the proxy too.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import re
import secrets
import threading
import time
import uuid
from collections import defaultdict, deque
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Callable

import jwt

ISSUER, AUDIENCE, ALGORITHM = "plsd-backend", "plsd-api", "HS256"
ROLES = ("viewer", "operator", "admin")
ROLE_RANK = {r: i for i, r in enumerate(ROLES)}
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,39}$")
MIN_PASSWORD, MAX_PASSWORD = 12, 128
_COMMON_PASSWORDS = {"password1234", "123456789012", "qwertyuiop12", "administrator", "changeme1234", "letmein123456", "welcome12345"}


class PasswordPolicyError(ValueError):
    pass


def validate_new_password(password: str, username: str = "") -> None:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        raise PasswordPolicyError(f"Password must be at least {MIN_PASSWORD} characters.")
    if len(password) > MAX_PASSWORD:
        raise PasswordPolicyError(f"Password must be at most {MAX_PASSWORD} characters.")
    low = password.lower()
    if username and username.lower() in low:
        raise PasswordPolicyError("Password must not contain the user name.")
    if low in _COMMON_PASSWORDS or len(set(password)) < 5:
        raise PasswordPolicyError("Password is too common or too repetitive.")


# ------------------------------------------------------------------------------------------------------------ passwords
_SCRYPT_R, _SCRYPT_P = 8, 3
MAX_CONCURRENT_HASHES = 3  # 3 * 32 MiB (N=2^15, r=8) = 96 MiB peak hashing memory (headroom inside 512 MiB instances)
HASH_WAIT_SECONDS = 10.0  # bounded wait before returning retryable 503 AUTH_BUSY
_hash_semaphore = threading.BoundedSemaphore(MAX_CONCURRENT_HASHES)
_dummy_lock = threading.Lock()


class HashCapacityError(RuntimeError):
    """Raised when too many scrypt password hashing operations are simultaneously in flight."""


@contextmanager
def _hash_slot(timeout: float | None = None):
    wait = HASH_WAIT_SECONDS if timeout is None else timeout
    if not _hash_semaphore.acquire(timeout=wait):
        raise HashCapacityError("Password hashing capacity temporarily exhausted.")
    try:
        yield
    finally:
        _hash_semaphore.release()


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def hash_password(password: str, log_n: int = 15) -> str:
    salt = secrets.token_bytes(16)
    n = 1 << log_n
    with _hash_slot():
        dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=_SCRYPT_R, p=_SCRYPT_P, maxmem=256 * 1024 * 1024, dklen=32)
    return f"scrypt${n}${_SCRYPT_R}${_SCRYPT_P}${_b64(salt)}${_b64(dk)}"


def verify_password(password: str, stored: str) -> bool:
    """Constant-time verification; any malformed stored hash simply fails."""
    try:
        scheme, n, r, p, salt, expected = stored.split("$")
        if scheme != "scrypt":
            return False
        n, r, p = int(n), int(r), int(p)
        if n > (1 << 20) or r > 32 or p > 16:  # refuse absurd parameters from a corrupted row
            return False
        salt_b, expected_b = base64.b64decode(salt), base64.b64decode(expected)
    except (ValueError, TypeError):
        return False
    with _hash_slot():
        try:
            dk = hashlib.scrypt(password.encode("utf-8"), salt=salt_b, n=n, r=r, p=p, maxmem=1024 * 1024 * 1024, dklen=len(expected_b))
            return hmac.compare_digest(dk, expected_b)
        except (ValueError, TypeError, OverflowError, MemoryError):
            return False


def needs_rehash(stored: str, log_n: int) -> bool:
    try:
        _, n, r, p, _, _ = stored.split("$")
        return int(n) < (1 << log_n) or int(r) < _SCRYPT_R or int(p) < _SCRYPT_P
    except ValueError:
        return True


_DUMMY_HASH: dict[int, str] = {}


def burn_password_check(password: str, log_n: int) -> None:
    """Spend the same time as a real verification (used for unknown user names so timing does not reveal them)."""
    h = _DUMMY_HASH.get(log_n)
    if h is None:
        with _dummy_lock:
            h = _DUMMY_HASH.get(log_n)
            if h is None:
                h = hash_password(secrets.token_urlsafe(12), log_n)
                _DUMMY_HASH[log_n] = h
    verify_password(password, h)


# ------------------------------------------------------------------------------------------------------------------ JWT
@dataclass(frozen=True)
class TokenClaims:
    user_id: int
    role: str
    token_version: int
    jti: str
    expires_at: int


def issue_token(secret: str, *, user_id: int, role: str, token_version: int, minutes: int, now: float | None = None) -> tuple[str, TokenClaims]:
    now_i = int(now if now is not None else time.time())
    jti = uuid.uuid4().hex
    payload = {
        "sub": str(user_id),
        "role": role,
        "tv": token_version,
        "jti": jti,
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": now_i,
        "nbf": now_i,
        "exp": now_i + minutes * 60,
    }
    return jwt.encode(payload, secret, algorithm=ALGORITHM), TokenClaims(user_id, role, token_version, jti, payload["exp"])


class TokenError(Exception):
    pass


def decode_token(secret: str, token: str) -> TokenClaims:
    try:
        p = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            audience=AUDIENCE,
            issuer=ISSUER,
            leeway=5,
            options={"require": ["exp", "iat", "nbf", "sub", "iss", "aud", "jti"]},
        )
        return TokenClaims(int(p["sub"]), str(p.get("role", "")), int(p.get("tv", -1)), str(p["jti"]), int(p["exp"]))
    except (jwt.PyJWTError, ValueError, TypeError) as e:
        raise TokenError(type(e).__name__) from e


def csrf_token(secret: str, jti: str) -> str:
    return hmac.new(secret.encode(), b"csrf:" + jti.encode(), hashlib.sha256).hexdigest()[:40]


def csrf_ok(secret: str, jti: str, presented: str | None) -> bool:
    return bool(presented) and hmac.compare_digest(csrf_token(secret, jti), presented or "")


# --------------------------------------------------------------------------------------------------------- rate limiting
class SlidingWindowLimiter:
    """``hit(key)`` returns (allowed, retry_after_seconds). Thread-safe; stale keys are purged and total keys are bounded."""

    def __init__(self, limit: int, window_seconds: float, clock: Callable[[], float] = time.monotonic, *, max_keys: int = 10_000):
        self.limit, self.window, self.clock = limit, window_seconds, clock
        self.max_keys = max(1, int(max_keys))
        self._hits: dict[str, deque] = defaultdict(deque)
        self._inflight: dict[str, int] = defaultdict(int)
        self._lock = threading.Lock()
        self._last_purge = clock()

    def _trim(self, q: deque, now: float) -> None:
        while q and q[0] <= now - self.window:
            q.popleft()

    def _purge_stale(self, now: float) -> None:
        for k in [k for k, q in self._hits.items() if (not q or q[-1] <= now - self.window) and not self._inflight.get(k)]:
            del self._hits[k]
        self._last_purge = now

    def _ensure_capacity(self, key: str, now: float) -> None:
        if now - self._last_purge > self.window:
            self._purge_stale(now)
        if key not in self._hits and len(self._hits) >= self.max_keys:
            self._purge_stale(now)
            while len(self._hits) >= self.max_keys:
                victim = next((k for k in self._hits if not self._inflight.get(k)), None)
                if victim is None:
                    break
                del self._hits[victim]

    def acquire(self, key: str) -> tuple[str, int]:
        """Atomically reserve an in-flight slot without recording a failure.

        Returns ``("ok", 0)``, ``("locked", retry_after)`` when confirmed failures reached ``limit``,
        or ``("busy", 1)`` when only confirmed failures + in-flight requests reached ``limit``.
        """
        now = self.clock()
        with self._lock:
            self._ensure_capacity(key, now)
            q = self._hits[key]
            self._trim(q, now)
            if len(q) >= self.limit:
                return "locked", max(1, int(q[0] + self.window - now) + 1) if q else 1
            if len(q) + self._inflight[key] >= self.limit:
                return "busy", 1
            self._inflight[key] += 1
            return "ok", 0

    def commit_failure(self, key: str) -> None:
        """Convert one in-flight slot into a confirmed failure timestamp atomically."""
        now = self.clock()
        with self._lock:
            cur = self._inflight.get(key, 0)
            if cur <= 1:
                self._inflight.pop(key, None)
            else:
                self._inflight[key] = cur - 1
            self._ensure_capacity(key, now)
            q = self._hits[key]
            self._trim(q, now)
            q.append(now)

    def release_inflight(self, key: str) -> None:
        """Release one in-flight slot without modifying confirmed failure counts."""
        with self._lock:
            cur = self._inflight.get(key, 0)
            if cur <= 1:
                self._inflight.pop(key, None)
            else:
                self._inflight[key] = cur - 1
            q = self._hits.get(key)
            if q is not None and not q and key not in self._inflight:
                self._hits.pop(key, None)

    def inflight(self, key: str) -> int:
        with self._lock:
            return self._inflight.get(key, 0)

    def hit(self, key: str, cost: int = 1) -> tuple[bool, int]:
        now = self.clock()
        with self._lock:
            if now - self._last_purge > self.window:
                self._purge_stale(now)
            if key not in self._hits and len(self._hits) >= self.max_keys:
                self._purge_stale(now)
                while len(self._hits) >= self.max_keys:
                    oldest = next(iter(self._hits))
                    del self._hits[oldest]
            q = self._hits[key]
            self._trim(q, now)
            if len(q) + cost > self.limit:
                return False, max(1, int(q[0] + self.window - now) + 1) if q else 1
            for _ in range(cost):
                q.append(now)
            return True, 0

    def count(self, key: str) -> int:
        now = self.clock()
        with self._lock:
            q = self._hits.get(key)
            if q is None:
                return 0
            self._trim(q, now)
            return len(q)

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._hits.clear()
                self._inflight.clear()
            else:
                self._hits.pop(key, None)


_FORWARDED_FOR_RE = re.compile(r'for=(?:"([^"]+)"|([^;,\s]+))', re.I)


def _parse_ip(candidate: str) -> str | None:
    """Validate and normalise an IPv4/IPv6 address token (stripping optional port/brackets); return None if invalid."""
    s = candidate.strip()
    if not s:
        return None
    if s.startswith("["):
        end = s.find("]")
        if end == -1:
            return None
        s = s[1:end]
    elif s.count(":") == 1 and "." in s:
        s = s.split(":", 1)[0]
    try:
        return str(ipaddress.ip_address(s))
    except ValueError:
        return None


def _forwarded_ips(header: str) -> list[str]:
    out = []
    for seg in header.split(","):
        m = _FORWARDED_FOR_RE.search(seg)
        if m:
            val = (m.group(1) or m.group(2) or "").strip()
            if val:
                out.append(val)
    return out


def client_ip(peer: str | None, forwarded_for: str | None, trusted_hops: int, *, forwarded: str | None = None) -> str:
    """The client address. X-Forwarded-For (or RFC 7239 Forwarded when XFF is absent) is honoured only for the configured
    number of trusted proxy hops, counted from the right (the left part of the header is attacker-controlled)."""
    if trusted_hops <= 0:
        return peer or "unknown"
    parts = [p.strip() for p in forwarded_for.split(",") if p.strip()] if forwarded_for else (_forwarded_ips(forwarded) if forwarded else [])
    if len(parts) < trusted_hops:
        return peer or "unknown"
    parsed = _parse_ip(parts[-trusted_hops])
    return parsed if parsed is not None else (peer or "unknown")


SENSITIVE_KEYS = re.compile(r"(pass(word)?|secret|token|authorization|cookie|api[-_]?key|csrf)", re.I)


def redact(obj):
    """Return a copy of a (nested) structure with values of sensitive-looking keys masked - used before anything is logged."""
    if isinstance(obj, dict):
        return {k: ("***" if isinstance(k, str) and SENSITIVE_KEYS.search(k) else redact(v)) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact(v) for v in obj]
    return obj
