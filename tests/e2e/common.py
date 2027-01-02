"""Shared helpers for the browser end-to-end scripts: sign-in through the real login form, CSRF-aware API calls, readiness pre-flight, reporting, and cleanup."""

import json, os, pathlib, re, urllib.request

URL = os.environ.get("APP_URL", "http://localhost:8080").rstrip("/")
USER = os.environ.get("E2E_USER", "")
PASSWORD = os.environ.get("E2E_PASSWORD", "")

SET_INPUT_BY_ID_JS = (
    "([id, v]) => { const e = document.getElementById(id); "
    "const s = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set; "
    "s.call(e, v); e.dispatchEvent(new Event('input', {bubbles: true})) }"
)
SET_INPUT_ELEMENT_JS = (
    "(el,v)=>{const s=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;s.call(el,v);el.dispatchEvent(new Event('input',{bubbles:true}))}"
)


def ensure_shots_dir(default):
    """Return the screenshot directory from E2E_SHOTS (or default), creating it if needed."""
    path = pathlib.Path(os.environ.get("E2E_SHOTS", default))
    path.mkdir(parents=True, exist_ok=True)
    return path


def format_inr(n):
    """Indian digit grouping (en-IN), matching the UI formatting."""
    s = str(int(round(n)))
    neg = s.startswith("-")
    s = s.lstrip("-")
    if len(s) > 3:
        s = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", s[:-3]) + "," + s[-3:]
    return ("-" if neg else "") + s


def nav_button(pg, label, nav_selector="nav", wait_ms=900):
    """Click a primary navigation button by exact accessible label."""
    pg.locator(nav_selector).get_by_role("button", name=label, exact=True).click()
    if wait_ms:
        pg.wait_for_timeout(wait_ms)


class Reporter:
    """Collects PASS/FAIL/SKIP check records and prints consistent summaries."""

    def __init__(self):
        self.results = []

    def check(self, area, name, ok, detail=""):
        status = "PASS" if ok else "FAIL"
        self.results.append((area, name, status, str(detail)))
        print(status, f"[{area}]", name, ("· " + str(detail)) if detail else "", flush=True)

    def skip(self, area, name, reason):
        self.results.append((area, name, "SKIP", reason))
        print("SKIP", f"[{area}]", name, "·", reason, flush=True)

    @property
    def passed(self):
        return [r for r in self.results if r[2] == "PASS"]

    @property
    def failed(self):
        return [r for r in self.results if r[2] == "FAIL"]

    @property
    def skipped(self):
        return [r for r in self.results if r[2] == "SKIP"]

    def exit_code(self):
        return 1 if self.failed else 0

    def print_summary(self, list_skipped=False):
        print(f"\ntests collected: {len(self.results)} | passed: {len(self.passed)} | failed: {len(self.failed)} | skipped: {len(self.skipped)}")
        if list_skipped:
            for r in self.skipped:
                print("  skipped:", r[0], r[1], "-", r[3])


def deactivate_users(usernames):
    """Switch off temporary test accounts, each on its own. Returns the names that may still be active."""
    left = set(usernames)
    try:
        users = http("/api/users")
    except Exception as e:
        print("cleanup note:", type(e).__name__)
        return left
    for u in users:
        if u["username"] not in left:
            continue
        try:
            if u["is_active"]:
                http(f"/api/users/{u['id']}", "PATCH", {"is_active": False})
            left.discard(u["username"])
        except Exception as e:
            print("cleanup note:", u["username"], type(e).__name__)
    return left


def preflight():
    """True only when the service answers /api/health/ready (database reachable and start-up complete)."""
    try:
        with urllib.request.urlopen(URL + "/api/health/ready", timeout=10) as r:
            h = json.loads(r.read())
        print(f"preflight: {URL}/api/health/ready -> {h}")
        if h.get("status") == "ready" and USER and PASSWORD:
            http("/api/iot/reset", "POST")  # the suites assert the seeded baseline: start from it (needs an admin account)
            print("inventory reset to the seeded baseline")
        return h.get("status") == "ready"
    except Exception as e:
        print("preflight failed:", e)
        return False


def login(pg, user=None, password=None):
    """Open the app, sign in through the login form and wait for the dashboard shell."""
    user, password = user or USER, password or PASSWORD
    if not user or not password:
        raise SystemExit("Set E2E_USER and E2E_PASSWORD (an existing account) to run the browser tests.")
    pg.goto(URL)
    if pg.locator("[data-testid=login-form]").count() == 0:
        btn = pg.locator("[data-testid=sign-in-btn]")
        btn.wait_for(state="visible", timeout=20000)
        btn.click()
    pg.wait_for_selector("[data-testid=login-form]", timeout=20000)
    pg.fill("#lu", user)
    pg.fill("#lp", password)
    pg.click("button[type=submit]")
    pg.wait_for_selector("[data-testid=user-name]", timeout=20000)


class _Resp:
    def __init__(self, d):
        self.status, self._d = d["status"], d["body"]

    @property
    def ok(self):
        return 200 <= self.status < 300

    def json(self):
        return self._d


def api(pg, method, path, body=None):
    """API call made from INSIDE the page (same cookies, same origin, CSRF header) - exactly what the single-page app does.
    (Playwright's out-of-page request client refuses to send Secure cookies over plain http, so it is not used here.)"""
    return _Resp(
        pg.evaluate(
            """async ([m, p, b]) => {
        const me = await (await fetch('/api/auth/session')).json();
        const r = await fetch(p, {method: m.toUpperCase(), credentials: 'same-origin', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': me.csrf_token},
                                  body: b === null ? undefined : JSON.stringify(b)});
        let body = null; try { body = await r.json(); } catch (e) {}
        return {status: r.status, body};
    }""",
            [method, path, body],
        )
    )


_token = None


def http(path, method="GET", body=None):
    """Server-side API helper with a Bearer token (signs in once). Used by the scripts for set-up and for reading the expected values."""
    global _token
    if _token is None:
        req = urllib.request.Request(
            URL + "/api/auth/login",
            method="POST",
            data=json.dumps({"username": USER, "password": PASSWORD}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            _token = json.loads(r.read())["access_token"]
    req = urllib.request.Request(
        URL + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + _token},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())
