"""Release gate T-2: scripts/smoke_test.py fails a backend that lacks `/api/dashboard/summary` (the live API before this release
answers 404 there), and passes one that serves it. Runs against a throw-away local HTTP server, never a real deployment."""
import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "smoke_test.py"

HEALTHY = {
    "/api/health/live": (200, {"status": "ok"}),
    "/api/health/ready": (200, {"status": "ready", "database": True}),
    "/api/health": (200, {"api": "up", "status": "ok", "data_notice": "simulated"}),
}


def _load_script():
    spec = importlib.util.spec_from_file_location("smoke_test_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def fake_api():
    routes = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            code, body = routes.get(self.path.split("?")[0], (404, {"detail": "Not Found"}))
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield routes, f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def test_smoke_fails_a_backend_without_the_dashboard_summary(fake_api, capsys):
    routes, url = fake_api
    routes.update(HEALTHY)
    assert _load_script().run_smoke_tests(url) is False
    assert "[FAIL] GET /api/dashboard/summary -> HTTP 404" in capsys.readouterr().out


def test_smoke_fails_a_summary_missing_a_top_level_key(fake_api, capsys):
    routes, url = fake_api
    smoke = _load_script()
    payload = {k: [] for k in smoke.SUMMARY_KEYS}
    del payload["transport"]
    routes.update(HEALTHY, **{"/api/dashboard/summary": (200, payload)})
    assert smoke.run_smoke_tests(url) is False
    assert "missing=['transport']" in capsys.readouterr().out


def test_smoke_passes_a_backend_that_serves_the_summary(fake_api, capsys):
    routes, url = fake_api
    smoke = _load_script()
    routes.update(HEALTHY, **{"/api/dashboard/summary": (200, {k: [] for k in smoke.SUMMARY_KEYS})})
    assert smoke.run_smoke_tests(url) is True
    assert "[PASS] GET /api/dashboard/summary" in capsys.readouterr().out


def test_smoke_reports_an_unreachable_backend_as_a_failure_not_a_traceback(capsys):
    assert _load_script().run_smoke_tests("http://127.0.0.1:9") is False      # port 9 (discard): nothing listens
    assert "[FAIL] GET /api/health/live -> HTTP 0" in capsys.readouterr().out


def test_summary_keys_match_the_typescript_interface():
    from tests.test_dashboard_summary_contract import TYPES_TS, parse_types
    interfaces, _ = parse_types(TYPES_TS.read_text(encoding="utf-8"))
    assert set(_load_script().SUMMARY_KEYS) == set(interfaces["DashboardSummary"])
