"""scripts/uptime_probe.py reports healthy only for a verified healthy answer. Runs against a throw-away local HTTP server."""

import importlib.util
import threading
import time
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("uptime_probe_under_test", ROOT / "scripts" / "uptime_probe.py")
up = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(up)

OK = (200, '{"status": "ok", "database": {"connected": true}}', {})
RATE_LIMITED = (429, "Too Many Requests", {})
ERROR_500 = (500, "Internal Server Error", {})
HANG = (None, "", {})


class Site:
    """Answers "/" and "/api/health" from lists; the last entry repeats."""

    def __init__(self):
        self.page, self.health, self.slept, self.hits = [(200, "<html>", {})], [OK], [], 0

    def run(self, **kw):
        return up.main(self.url, **{"timeout": 5, "sleep": self.slept.append, **kw})


@pytest.fixture()
def site(monkeypatch, tmp_path):
    s, release = Site(), threading.Event()
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    s.headline = lambda: (tmp_path / "output").read_text(encoding="utf-8")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            answers = s.health if self.path == "/api/health" else s.page
            s.hits += self.path == "/api/health"
            code, body, headers = answers.pop(0) if len(answers) > 1 else answers[0]
            if code is None:
                release.wait(10)
                return
            self.send_response(code)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    s.url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield s
    finally:
        release.set()
        server.shutdown()
        server.server_close()


def test_200_with_a_healthy_database_is_healthy(site, capsys):
    assert site.run() == 0
    assert site.headline().startswith("headline=HEALTHY") and "::error" not in capsys.readouterr().out and site.slept == []


@pytest.mark.parametrize(
    "body",
    [
        '{"status": "degraded", "database": {"connected": false}}',
        '{"status": "ok", "database": {"connected": false}}',
        '{"status": "ok", "database": {"connected": "false"}}',
        '{"status": "ok"}',
        "[]",
        "<html>Just a moment</html>",
        "",
    ],
)
def test_200_without_a_healthy_database_is_down(site, body):
    site.health = [(200, body, {})]
    assert site.run() == 1
    assert site.headline().startswith("headline=DOWN: API and database: HTTP 200, but")


def test_only_429_is_inconclusive_and_never_green(site, capsys):
    site.health = [RATE_LIMITED]
    assert site.run() == 2
    assert site.headline().startswith("headline=INCONCLUSIVE: health not verified, API and database: HTTP 429")
    assert "::error title=Production uptime INCONCLUSIVE::" in capsys.readouterr().out
    assert site.hits == 5 and site.slept == list(up.BACKOFF)


def test_500_is_down(site, capsys):
    site.health = [ERROR_500]
    assert site.run() == 1
    assert "HTTP 500" in site.headline() and "::error title=Production uptime DOWN::" in capsys.readouterr().out
    assert site.hits == 5


def test_request_timeout_is_down(site):
    site.health = [HANG]
    began = time.monotonic()
    assert site.run(timeout=0.3) == 1
    assert "no answer within 0.3 s" in site.headline() and time.monotonic() - began < 8


def test_refused_connection_is_down(site):
    site.url = "http://127.0.0.1:1"
    assert site.run(timeout=0.3) == 1


def test_a_later_healthy_answer_is_healthy(site):
    site.health = [ERROR_500, RATE_LIMITED, OK]
    assert site.run() == 0


@pytest.mark.parametrize("answers", [[ERROR_500, RATE_LIMITED], [RATE_LIMITED, RATE_LIMITED, ERROR_500, RATE_LIMITED]])
def test_429_does_not_hide_a_real_failure(site, answers):
    site.health = answers
    assert site.run() == 1
    assert "HTTP 500" in site.headline()


def test_a_down_or_rate_limited_web_client_is_not_green(site):
    site.page = [RATE_LIMITED]
    assert site.run() == 2
    site.health = [ERROR_500]
    assert site.run() == 1
    site.page, site.health = [ERROR_500], [OK]
    assert site.run() == 1


def test_retry_after_lengthens_the_wait_but_never_shortens_it(site):
    site.health = [(429, "", {"Retry-After": "100"}), (429, "", {"Retry-After": "1"}), OK]
    assert site.run() == 0
    assert site.slept == [100, up.BACKOFF[1]]


def test_a_retry_after_beyond_the_budget_ends_the_run_without_another_request(site):
    site.health = [(429, "", {"Retry-After": "86400"})]
    assert site.run() == 2
    assert site.hits == 1 and site.slept == []


def test_retry_after_formats():
    assert up.retry_after("120") == 120 and up.retry_after("-5") == 0
    assert up.retry_after(None) == 0 and up.retry_after("soon") == 0
    assert 50 < up.retry_after(format_datetime(datetime.now(timezone.utc) + timedelta(seconds=60), usegmt=True)) <= 60
    assert up.retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 0


def test_the_workflow_cannot_turn_a_failed_probe_green():
    text = (ROOT / ".github/workflows/uptime.yml").read_text(encoding="utf-8")
    wf = yaml.safe_load(text)
    assert wf[True]["schedule"] == [{"cron": "17 */6 * * *"}] and wf["permissions"] == {}  # YAML 1.1 reads the key `on` as True
    assert "continue-on-error" not in text and "exit 0" not in text and "|| true" not in text
    assert wf["jobs"]["probe"]["steps"][-1]["run"].startswith("python3 scripts/uptime_probe.py https://")
    assert "needs.probe.outputs.headline" in wf["jobs"]["verdict"]["name"] and wf["jobs"]["verdict"]["if"] == "always()"
    assert wf["jobs"]["verdict"]["steps"][0]["run"] == 'test "${{ needs.probe.result }}" = success'
    attempts = len(up.BACKOFF) + 1
    worst = 2 * (min(up.BUDGET, sum(up.BACKOFF) + attempts * up.TIMEOUT) + up.TIMEOUT)
    assert worst < wf["jobs"]["probe"]["timeout-minutes"] * 60  # the probe always reaches its own verdict
