#!/usr/bin/env python3
"""V8 browser checks of the operations UI: figures equal the API, outages are named correctly and recover, every page in both themes at three
sizes (no sideways scroll, no placeholder garbage, WCAG AA text contrast, named controls), no dead buttons, keyboard handling of dialogs.

    APP_URL=... E2E_USER=<admin> E2E_PASSWORD=<password> python tests/e2e/e2e_v8_operations.py
"""

import os, re, sys
from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import URL, Reporter, login, http, preflight

rep = Reporter()
check = rep.check


def nums(s):
    return [int(x.replace(",", "")) for x in re.findall(r"\d[\d,]*", s)]


# Every visible text run against the first opaque background behind it; text over the map tiles is left out (no computable background).
CONTRAST = """() => {
  const c = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
  const rgba = s => { c.clearRect(0, 0, 1, 1); c.fillStyle = s; c.fillRect(0, 0, 1, 1); const d = c.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255]; };
  const over = (a, b) => [0, 1, 2].map(i => a[i] * a[3] + b[i] * (1 - a[3])).concat(1);
  const lum = a => { const f = a.slice(0, 3).map(v => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }); return .2126 * f[0] + .7152 * f[1] + .0722 * f[2]; };
  const bad = [], w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT); let n = 0;
  while (w.nextNode()) {
    const t = w.currentNode.textContent.trim(), e = w.currentNode.parentElement;
    if (!t || !e || e.closest('.leaflet-container, svg, script, style, .sr-only, option, :disabled')) continue;
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    if (r.width < 2 || r.height < 2 || s.visibility === 'hidden' || !e.checkVisibility({checkOpacity: true})) continue;
    const stack = []; let op = 1;
    for (let p = e; p; p = p.parentElement) { const q = getComputedStyle(p); op *= +q.opacity; const b = rgba(q.backgroundColor); if (b[3] > 0) { stack.push(b); if (b[3] === 1) break; } }
    let bg = [255, 255, 255, 1]; for (const b of stack.reverse()) bg = over(b, bg);
    let fg = rgba(s.color); fg[3] *= op; fg = over(fg, bg);
    const [x, y] = [lum(fg), lum(bg)].sort((a, b) => b - a), ratio = (x + .05) / (y + .05), px = parseFloat(s.fontSize), big = px >= 24 || (px >= 18.66 && +s.fontWeight >= 700);
    n++; if (ratio < (big ? 3 : 4.5)) bad.push(ratio.toFixed(2) + ' ' + t.slice(0, 40));
  }
  return [n, [...new Set(bad)]];
}"""
UNNAMED = """() => [...document.querySelectorAll('button, a[href], input, select, textarea, [role=button]')].filter(e => e.checkVisibility() && !e.closest('.leaflet-container'))
  .filter(e => !(e.innerText || '').trim() && !e.getAttribute('aria-label') && !e.getAttribute('title') && !e.getAttribute('aria-labelledby') && !(e.labels && e.labels.length)).map(e => e.outerHTML.slice(0, 90))"""
SMALL = """() => [...document.querySelectorAll('button, select, input:not([type=checkbox]):not([type=range])')].filter(e => e.checkVisibility() && !e.closest('.leaflet-container'))
  .map(e => [e.getBoundingClientRect(), (e.innerText || e.id).slice(0, 25)]).filter(([r]) => r.width > 1 && (r.height < 24 || r.width < 24)).map(([r, t]) => `${t} ${Math.round(r.width)}x${Math.round(r.height)}`)"""
GARBAGE = re.compile(r"\b(NaN|undefined|null)\b|\[object Object\]|Invalid Date")
PAGES = {
    "dashboard": "dashboard",
    "map": "map?loc=Base_04",
    "inventory": "inventory",
    "forecast": "forecast?loc=Base_04&sup=Water",
    "simulation": "simulation",
    "models": "models",
    "system": "system",
}

if not preflight():
    sys.exit(2)
with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1440, "height": 1000})
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)[:200]))
    get = lambda path: pg.evaluate("p => fetch(p).then(r => r.json())", path)

    # ---- figures equal the API
    pg.goto(URL + "/dashboard")
    pg.wait_for_selector("[data-testid=decisions-list]")
    d, inv = get("/api/dashboard/summary?limit=20"), get("/api/inventory")
    tr = d["transport"]
    fwd = [x for x in get("/api/locations") if x["kind"] == "FORWARD"]
    crit = sorted(x["id"] for x in fwd if x["status"] == "CRITICAL")
    kp = pg.inner_text("[data-testid=dashboard-kpis]")
    ts = pg.inner_text("[data-testid=transport-summary]")
    check("Figures", "critical locations equal the API", f"{len(crit)} of {len(fwd)}" in kp and all(c in kp for c in crit), crit)
    check("Figures", "soonest stockout is the lowest cover of all positions", f"{min(i['days_left'] for i in inv if i['days_left'] is not None):.1f}" in kp)
    want = [[round(s[k]) for k in ("need", "allocated", "unmet")] for s in tr["by_supply"]]
    rows = [nums(" ".join(r.locator("td").all_inner_texts()[1:4])) for r in pg.locator("[data-testid=transport-summary] tbody tr").all()]
    check("Figures", "the plan lists every supply with its own need, planned and unmet quantity", rows == want, rows)
    pg.goto(URL + "/inventory")
    pg.wait_for_selector("[data-testid=item-count]")
    for st in ("Critical", "Warning", "Normal"):
        want = sum(i["status"] == st.upper() for i in inv)
        pg.locator("main button", has_text=re.compile(f"^{st}")).first.click()
        pg.wait_for_timeout(250)
        check(
            "Figures",
            f"{st.lower()} filter lists the positions the API reports",
            nums(pg.inner_text("[data-testid=item-count]"))[0] == want == pg.locator("main table").first.locator("tbody tr").count(),
            want,
        )
    cmp_ = get("/api/routes/compare?destination=Base_04")
    pg.goto(URL + "/map?loc=Base_04")
    pg.wait_for_selector("[data-testid=route-selected]")
    check(
        "Figures",
        "the selected route and its reason come from the API",
        cmp_["selected"] in pg.inner_text("[data-testid=route-selected]") and pg.inner_text("[data-testid=route-reason]") == cmp_["reason"],
    )
    check(
        "Figures",
        "every candidate route has a column",
        all(pg.locator("main th", has_text=r["id"]).count() for r in cmp_["routes"]),
        [r["id"] for r in cmp_["routes"]],
    )

    # ---- outages: the right cause is named, the database is not blamed, the page recovers
    host429 = dict(status=429, content_type="text/html", headers={"x-render-routing": "hibernate-rate-limited"}, body="<html>Too Many Requests</html>")
    host429_json = dict(
        status=429,
        content_type="application/json",
        headers={"x-render-routing": "hibernate-rate-limited"},
        body='{"error":"rate_limit","message":"Too many requests"}',
    )
    for name, kw, label in (
        ("host 429 page", host429, "SERVER ASLEEP"),
        ("host 429 json", host429_json, "SERVER ASLEEP"),
        ("host 502 page", dict(status=502, content_type="text/html", body="<html>Bad Gateway</html>"), "UNREACHABLE"),
    ):
        q = ctx.new_page()
        q.route("**/api/**", lambda r, _, kw=kw: r.fulfill(**kw))
        q.goto(URL + "/dashboard")
        q.wait_for_selector("[data-testid=service-banner]", timeout=15000)
        check(
            "Outage",
            f"{name}: status reads {label} and the database is not blamed",
            q.inner_text("[data-testid=service-status]").strip() == label and q.inner_text("[data-testid=db-status]").strip() == "not checked",
            q.inner_text("[data-testid=service-status]"),
        )
        q.unroute("**/api/**")
        q.click("[data-testid=check-now]")
        q.wait_for_selector("[data-testid=decisions-list]", timeout=15000)
        check("Outage", f"{name}: the page recovers without a reload", q.locator("[data-testid=service-banner]").count() == 0)
        q.close()
    for code in (401, 403, 404, 429, 500, 503):
        q = ctx.new_page()
        q.route(
            "**/api/dashboard/summary*", lambda r, _, code=code: r.fulfill(status=code, content_type="application/json", body='{"code":"X","detail":"refused"}')
        )
        q.goto(URL + "/dashboard")
        q.wait_for_selector("[data-testid=compatibility-notice]" if code == 404 else "main [role=alert]", timeout=15000)
        check(
            "Outage",
            f"summary {code}: " + ("older-API view is used" if code == 404 else "error is shown, older-API view is not used"),
            (q.locator("[data-testid=compatibility-notice]").count() == 1) == (code == 404),
        )
        q.close()
    q = ctx.new_page()
    q.route(
        "**/api/inventory*", lambda r: r.fulfill(status=503, content_type="application/json", body='{"code":"DB_UNAVAILABLE","detail":"Database unavailable."}')
    )
    q.goto(URL + "/inventory")
    q.wait_for_selector("main [role=alert]", timeout=15000)
    shown = q.inner_text('[aria-label="Inventory filters"] [aria-label=Risk]') + q.inner_text("[data-testid=item-count]")
    check("Outage", 'inventory 503: no counts are shown, so an outage never reads as "0 critical"', not re.search(r"\d", shown), shown)
    q.close()

    # ---- every page, both themes, three sizes
    for theme in ("dark", "light"):
        for w, h in ((1440, 900), (768, 1024), (375, 812)):
            c2 = b.new_context(viewport={"width": w, "height": h})
            c2.add_init_script(f"localStorage.setItem('plsd-theme', '{theme}')")
            q = c2.new_page()
            q.on("pageerror", lambda e: errors.append(str(e)[:200]))
            wide, junk, low, unnamed, small, n = [], [], [], [], [], 0
            for name, path in PAGES.items():
                q.goto(f"{URL}/{path}")
                q.wait_for_load_state("networkidle")
                q.wait_for_timeout(350)
                if q.evaluate("document.documentElement.scrollWidth > innerWidth"):
                    wide.append(name)
                g = GARBAGE.search(q.inner_text("main"))
                junk += [f"{name}: {g.group(0)}"] if g else []
                k, bad = q.evaluate(CONTRAST)
                n += k
                low += [f"{name}: {x}" for x in bad]
                unnamed += q.evaluate(UNNAMED)
                small += [f"{name}: {x}" for x in q.evaluate(SMALL)]
            tag = f"{theme} {w}px"
            check(tag, "no page scrolls sideways", not wide, wide)
            check(tag, "no NaN, undefined, null or Invalid Date", not junk, junk)
            check(tag, f"text contrast meets WCAG AA ({n} text runs)", not low, low[:6])
            check(tag, "every control has a name", not unnamed, unnamed[:3])
            check(tag, "targets are at least 24x24 px", not small, small[:5])
            c2.close()

    # ---- signed in as administrator: no dead buttons, dialogs keep the focus
    login(pg)
    snap = lambda: pg.evaluate(
        "document.body.innerText + location.href + (document.querySelector('.leaflet-proxy')?.style.transform || '') + [...document.querySelectorAll('[aria-pressed],[aria-expanded],input,select,details')].map(e => [e.ariaPressed, e.ariaExpanded, e.value, e.open]).join()"
    )
    dead, clicked = [], 0
    reqs = []
    pg.on("request", lambda r: reqs.append(r.url) if "/api/" in r.url and "/api/health" not in r.url else None)
    for name, path in PAGES.items():
        pg.goto(f"{URL}/{path}")
        pg.wait_for_load_state("networkidle")
        labels = list(
            dict.fromkeys(
                re.sub(r"\s+", " ", t).strip()
                for t in pg.evaluate(
                    "[...document.querySelectorAll('main button')].filter(e => e.checkVisibility() && !e.disabled && e.ariaPressed !== 'true' && !e.closest('td, tr, .leaflet-container') && !e.matches('[data-testid=critical-chip]')).map(e => e.innerText)"
                )
            )
        )
        for lab in [x for x in labels if x][:14]:
            pg.goto(f"{URL}/{path}")
            pg.wait_for_load_state("networkidle")
            hit = [x for x in pg.locator("main button:visible").all() if re.sub(r"\s+", " ", x.inner_text()).strip() == lab]
            if not hit or hit[0].is_disabled():
                continue
            if name == "simulation" and lab == "Reset":
                pg.get_by_role("button", name="Severe weather").click()
            if lab == "Reset view":
                pg.locator(".leaflet-control-zoom-in").click()
                pg.wait_for_timeout(600)  # a map that has not moved has nothing to reset
            before = snap()
            reqs.clear()
            hit[0].click()
            clicked += 1
            pg.wait_for_timeout(350)
            if snap() == before and not reqs:
                dead.append(f"{name}: {lab}")
    check("Controls", f"no dead buttons ({clicked} clicked)", not dead and clicked > 25, dead)
    pg.goto(URL + "/system")
    pg.click("[data-testid=critical-chip]")
    pg.wait_for_url("**/dashboard*")
    check("Controls", "the critical-bases button opens the dashboard", True)
    pg.goto(URL + "/inventory")
    pg.wait_for_selector("[data-testid=reset-inventory]")
    opener = pg.locator("[data-testid=reset-inventory]").first
    opener.focus()
    pg.keyboard.press("Enter")
    pg.wait_for_selector("[data-testid=confirm-dialog]")
    inside = True
    for _ in range(8):
        pg.keyboard.press("Tab")
        inside &= pg.evaluate("!!document.activeElement.closest('[data-testid=confirm-dialog]')")
    check("Keyboard", "Tab stays inside an open dialog", inside)
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(200)
    check(
        "Keyboard",
        "Escape closes it and focus returns to the opener",
        pg.locator("[data-testid=confirm-dialog]").count() == 0 and pg.evaluate("document.activeElement.dataset.testid") == "reset-inventory",
    )
    # While the reset is on its way, the dialog can be neither closed nor sent twice.
    held = []
    pg.route("**/api/iot/reset", lambda route: held.append(route))
    pg.keyboard.press("Enter")
    pg.fill("[data-testid=confirm-input]", "RESET")
    pg.click("[data-testid=confirm-submit]")
    pg.wait_for_selector("[data-testid=confirm-submit]:disabled")
    pg.keyboard.press("Escape")
    pg.mouse.click(5, 5)
    pg.locator("[data-testid=confirm-dialog]").dispatch_event("submit")
    pg.wait_for_timeout(300)
    check(
        "Reset",
        "the dialog stays open and sends one request while it works",
        pg.locator("[data-testid=confirm-cancel]").is_disabled() and len(held) == 1,
        len(held),
    )
    held[0].continue_()
    pg.wait_for_selector("[data-testid=confirm-dialog]", state="detached")
    check("Reset", "it closes when the reset is done", True)
    check("Console", "no uncaught page errors during the whole run", not errors, errors[:2])
    b.close()
http("/api/iot/reset", "POST")
rep.print_summary()
sys.exit(rep.exit_code())
