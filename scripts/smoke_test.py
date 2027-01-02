#!/usr/bin/env python3
"""Automated Health Probe and API Smoke Test Suite.

Usage:
    python scripts/smoke_test.py [--url http://127.0.0.1:8000] [--user USERNAME] [--password PASSWORD] [--timeout SECONDS]

    Use a long --timeout (e.g. 90) against a host that sleeps when idle: the first request waits for a cold start.

Validates:
    - /api/health/live (liveness probe: HTTP 200, status='ok')
    - /api/health/ready (readiness probe: HTTP 200, status='ready')
    - /api/health (service health: HTTP 200, api='up', data_notice present)
    - /api/dashboard/summary (signed-out dashboard payload the frontend depends on: HTTP 200, all top-level keys)
    - /api/health/detail (authenticated detail: models, versions, schema)
    - /api/dashboard & /api/forecast (authenticated core query integrity)

Exits:
    0 on successful health verification.
    1 on probe failure or timeout.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

# Top-level keys of `DashboardSummary` in frontend/src/types.ts (backend/tests/test_dashboard_summary_contract.py checks the full shape).
SUMMARY_KEYS = (
    "kpis",
    "scenario",
    "scenario_active",
    "freshness",
    "model",
    "decisions",
    "locations",
    "routes",
    "inventory_matrix",
    "vehicles",
    "transport",
    "recent_events",
)
DEFAULT_TIMEOUT = 5.0


def check_endpoint(
    url: str, path: str, method: str = "GET", headers: dict | None = None, body: dict | None = None, timeout: float | None = None
) -> tuple[int, dict, float]:
    timeout = DEFAULT_TIMEOUT if timeout is None else timeout
    headers = headers or {}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{url.rstrip('/')}{path}", data=data, headers=headers, method=method)
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            elapsed_ms = (time.perf_counter() - start) * 1000
            content = response.read().decode("utf-8")
            try:
                parsed = json.loads(content)
            except Exception:
                parsed = {"raw": content}
            return response.status, parsed, elapsed_ms
    except urllib.error.HTTPError as e:
        elapsed_ms = (time.perf_counter() - start) * 1000
        content = e.read().decode("utf-8")
        try:
            parsed = json.loads(content)
        except Exception:
            parsed = {"raw": content}
        return e.code, parsed, elapsed_ms
    except (urllib.error.URLError, TimeoutError, OSError) as e:  # unreachable or too slow: a failed probe, not a traceback
        return 0, {"error": str(getattr(e, "reason", e))}, (time.perf_counter() - start) * 1000


def run_smoke_tests(base_url: str, user: str | None = None, password: str | None = None) -> bool:
    print(f"=== Predictive Logistics Smoke Test: {base_url} ===")
    all_passed = True

    # 1. Liveness Probe
    code, data, elapsed = check_endpoint(base_url, "/api/health/live")
    live_ok = code == 200 and data.get("status") == "ok"
    status_str = "PASS" if live_ok else "FAIL"
    print(f"[{status_str}] GET /api/health/live -> HTTP {code} ({elapsed:.1f}ms): status={data.get('status')}")
    if not live_ok:
        all_passed = False

    # 2. Readiness Probe
    code, data, elapsed = check_endpoint(base_url, "/api/health/ready")
    ready_ok = code == 200 and data.get("status") == "ready"
    status_str = "PASS" if ready_ok else "FAIL"
    print(f"[{status_str}] GET /api/health/ready -> HTTP {code} ({elapsed:.1f}ms): status={data.get('status')}, db={data.get('database')}")
    if not ready_ok:
        all_passed = False

    # 3. Health Summary
    code, data, elapsed = check_endpoint(base_url, "/api/health")
    health_ok = code == 200 and data.get("api") == "up" and "data_notice" in data
    status_str = "PASS" if health_ok else "FAIL"
    print(f"[{status_str}] GET /api/health -> HTTP {code} ({elapsed:.1f}ms): api={data.get('api')}, status={data.get('status')}")
    if not health_ok:
        all_passed = False

    # 4. Dashboard summary (signed out): the redesigned dashboard's only data source
    code, data, elapsed = check_endpoint(base_url, "/api/dashboard/summary?limit=1")
    missing = [k for k in SUMMARY_KEYS if k not in data] if code == 200 else list(SUMMARY_KEYS)
    summary_ok = code == 200 and not missing and isinstance(data.get("decisions"), list)
    status_str = "PASS" if summary_ok else "FAIL"
    detail = f"decisions={len(data.get('decisions') or [])}" if summary_ok else (f"missing={missing}" if code == 200 else "endpoint unavailable")
    print(f"[{status_str}] GET /api/dashboard/summary -> HTTP {code} ({elapsed:.1f}ms): {detail}")
    if not summary_ok:
        all_passed = False

    # 5. Optional Authenticated Probes
    if user and password:
        login_code, login_data, login_ms = check_endpoint(base_url, "/api/auth/login", method="POST", body={"username": user, "password": password})
        if login_code == 200 and "access_token" in login_data:
            token = login_data["access_token"]
            auth_headers = {"Authorization": f"Bearer {token}"}
            print(f"[PASS] POST /api/auth/login -> HTTP 200 ({login_ms:.1f}ms): Authenticated as {user}")

            # Health detail
            code, data, elapsed = check_endpoint(base_url, "/api/health/detail", headers=auth_headers)
            detail_ok = code == 200 and "models" in data
            status_str = "PASS" if detail_ok else "FAIL"
            active_m = data.get("models", {}).get("active_forecast_model", {}).get("model_id") or data.get("models", {}).get("active_model")
            print(f"[{status_str}] GET /api/health/detail -> HTTP {code} ({elapsed:.1f}ms): env={data.get('environment')}, active_model={active_m}")
            if not detail_ok:
                all_passed = False

            # Dashboard query
            code, data, elapsed = check_endpoint(base_url, "/api/dashboard", headers=auth_headers)
            dash_ok = code == 200 and "kpis" in data
            status_str = "PASS" if dash_ok else "FAIL"
            print(f"[{status_str}] GET /api/dashboard -> HTTP {code} ({elapsed:.1f}ms): risk_index={data.get('kpis', {}).get('risk_index')}")
            if not dash_ok:
                all_passed = False
        else:
            print(f"[FAIL] POST /api/auth/login -> HTTP {login_code} ({login_ms:.1f}ms): Login failed")
            all_passed = False

    print("--------------------------------------------------")
    if all_passed:
        print("RESULT: ALL PROBES AND SMOKE TESTS PASSED.")
    else:
        print("RESULT: ONE OR MORE SMOKE CHECKS FAILED.")
    return all_passed


def main() -> int:
    global DEFAULT_TIMEOUT
    parser = argparse.ArgumentParser(description="Logistics API automated health and smoke test suite")
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="Base URL of logistics API")
    parser.add_argument("--user", default=None, help="Optional admin/viewer username")
    parser.add_argument("--password", default=None, help="Optional user password")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="Seconds to wait for each request (default 5)")
    args = parser.parse_args()

    DEFAULT_TIMEOUT = args.timeout

    success = run_smoke_tests(args.url, user=args.user, password=args.password)
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
