#!/usr/bin/env python3
"""Check a deployed site, its API and its database from outside. Used by .github/workflows/uptime.yml; standard library only.

    python scripts/uptime_probe.py https://site.example

Exit code 0: healthy. 1: down. 2: inconclusive, every answer was HTTP 429, so nothing is known about the health.
Only a verified healthy answer exits 0.
"""
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

HEALTHY, DOWN, INCONCLUSIVE = 0, 1, 2
LABEL = {HEALTHY: "HEALTHY", DOWN: "DOWN", INCONCLUSIVE: "INCONCLUSIVE"}
TIMEOUT = 90                    # seconds per request; the free API host can take about a minute to wake
BACKOFF = (15, 30, 60, 120)     # seconds between attempts, unless the server asks for more with Retry-After
BUDGET = 600                    # no new attempt starts later than this many seconds after the first


def retry_after(value):
    """Seconds asked for by a Retry-After header (a number or an HTTP date); 0 when absent or unreadable."""
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        pass
    try:
        when = parsedate_to_datetime(value)
        return max(0.0, (when.replace(tzinfo=when.tzinfo or timezone.utc) - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        return 0


def page_ok(body):
    return bool(body.strip())


def health_ok(body):
    try:
        data = json.loads(body)
        return data["status"] == "ok" and data["database"]["connected"] is True
    except (ValueError, KeyError, TypeError):
        return False


def attempt(url, ok, timeout):
    """One request: (outcome, reason, seconds the server asked to wait)."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "uptime-probe"}), timeout=timeout) as r:
            if r.status == 200 and ok(r.read()):
                return HEALTHY, "HTTP 200", 0
            return DOWN, f"HTTP {r.status}, but the answer does not say that the service and its database are healthy", 0
    except urllib.error.HTTPError as e:
        outcome = INCONCLUSIVE if e.code == 429 else DOWN
        return outcome, f"HTTP {e.code}" + (" (rate limited)" if e.code == 429 else ""), retry_after(e.headers.get("Retry-After"))
    except (OSError, http.client.HTTPException) as e:       # refused, DNS, TLS, timeout, broken answer
        cause = getattr(e, "reason", e)
        return DOWN, f"no answer within {timeout} s" if isinstance(cause, TimeoutError) else f"no usable answer ({type(cause).__name__})", 0


def probe(name, url, ok, timeout=TIMEOUT, sleep=time.sleep, clock=time.monotonic):
    """Try until healthy. One real failure outweighs any number of 429 answers."""
    start, failure = clock(), None
    for wait in (*BACKOFF, None):
        outcome, reason, asked = attempt(url, ok, timeout)
        print(f"{name}: {reason}", flush=True)
        if outcome == HEALTHY:
            return HEALTHY, reason
        if outcome == DOWN:
            failure = reason
        if wait is None:
            break
        wait = max(wait, asked)
        if clock() - start + wait > BUDGET:
            print(f"{name}: the next attempt would be in {wait:.0f} s, too late for this run", flush=True)
            break
        sleep(wait)
    return (DOWN, failure) if failure else (INCONCLUSIVE, reason)


def main(site, **kw):
    site = site.rstrip("/")
    results = [(name, *probe(name, site + path, ok, **kw)) for name, path, ok in
               (("Web client", "/", page_ok), ("API and database", "/api/health", health_ok))]
    codes = [code for _, code, _ in results]
    code = DOWN if DOWN in codes else max(codes)
    detail = "; ".join(f"{name}: {reason}" for name, c, reason in results if c == code)
    headline = {HEALTHY: "HEALTHY: site, API and database answered",
                DOWN: f"DOWN: {detail}",
                INCONCLUSIVE: f"INCONCLUSIVE: health not verified, {detail}"}[code]
    print(headline if code == HEALTHY else f"::error title=Production uptime {LABEL[code]}::{headline}", flush=True)
    for variable, line in (("GITHUB_OUTPUT", f"headline={headline}"), ("GITHUB_STEP_SUMMARY", f"**{headline}**")):
        if os.environ.get(variable):
            with open(os.environ[variable], "a", encoding="utf-8") as f:
                f.write(line + "\n")
    return code


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
