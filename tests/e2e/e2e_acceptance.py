#!/usr/bin/env python3
"""The main acceptance path, done by a visitor in a real browser: inspect stock, forecast, find shortages, see the
place affected, simulate a disruption, read its impact, get a replenishment plan, compare two scenarios and save a planning report.

    APP_URL=... E2E_USER=<admin> E2E_PASSWORD=<password> python tests/e2e/e2e_acceptance.py
"""

import os, pathlib, sys
from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import URL, Reporter, ensure_shots_dir, login, http, preflight

SHOTS = ensure_shots_dir("e2e-shots")
rep = Reporter()
check = rep.check


if not preflight():
    sys.exit(2)
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True).new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)[:200]))
    text = lambda sel: pg.locator(sel).inner_text()
    api = lambda path: http(path)

    pg.goto(URL + "/inventory")
    pg.wait_for_selector("[data-testid=uneven-stock] table")
    pg.wait_for_selector("text=Stock positions")
    inv = api("/api/inventory")
    uneven = api("/api/allocation")["uneven_stock"]
    check("1 stock", "stock positions of every base are listed", len(inv) == 50 and "Stock positions" in pg.inner_text("main"), len(inv))
    check(
        "1 stock",
        "uneven stock between bases equals the API",
        all(f"({u['coverable_pct']}%)" in text("[data-testid=uneven-stock]") for u in uneven),
        [u["supply"] for u in uneven],
    )

    pg.goto(URL + "/forecast?loc=Base_04&sup=Water")
    pg.wait_for_selector("main svg.recharts-surface")
    check("2 forecast", "a demand forecast is drawn for the chosen base and supply", "Base_04" in pg.inner_text("main") and "Water" in pg.inner_text("main"))

    pg.goto(URL + "/dashboard")
    pg.wait_for_selector("[data-testid=risk-matrix]")
    crit = [i for i in inv if i["status"] == "CRITICAL"]
    check("3 shortages", "the dashboard names the critical shortages", str(len(crit)) in text("[data-testid=dashboard-kpis]"), len(crit))
    used = [v for v in api("/api/allocation")["vehicle_use"] if v["used_pct"] is not None]
    fleet = pg.locator('table:has(th:has-text("Used"))').first.inner_text()
    check("3 shortages", "vehicle use equals the API", all(f"{v['used_pct']}%" in fleet for v in used), [f"{v['vehicle']} {v['used_pct']}%" for v in used])

    pg.goto(URL + "/map?loc=Base_03")
    pg.wait_for_selector("[data-testid=route-selected]")
    check("4 places", "the map screen shows the affected base and its route", "R02" in text("[data-testid=route-selected]"))

    pg.goto(URL + "/simulation")
    pg.wait_for_selector("[data-testid=closed_depots] button")
    pg.click('[data-testid=closed_depots] button:has-text("Depot_A")')
    pg.click('[data-testid=closed_routes] button:has-text("R08")')
    pg.click('button:has-text("Run simulation")')
    pg.wait_for_selector("[data-testid=sim-why]")
    want = api("/api/simulation/preview?closed_depots=Depot_A&closed_routes=R08")
    why = text("[data-testid=sim-why]")
    check("5 disruption", "a visitor can lose a depot and a route without signing in", "Depot_A out of use" in why and "R08" in why)
    check(
        "6 impact", "the effect on deliveries is stated per base", "No usable route is left to Base_03, Base_04" in why, want["after"]["critical_below_minimum"]
    )
    check(
        "6 impact",
        "before and after equal the API",
        f"{want['before']['unmet_items']}" in text("[data-testid=sim-headline]") and f"{want['after']['unmet_items']}" in text("[data-testid=sim-headline]"),
        f"{want['before']['unmet_items']} -> {want['after']['unmet_items']}",
    )
    pg.wait_for_function("document.querySelector('[data-testid=response-list]').innerText.includes('Dispatch first')")
    losses = text("[data-testid=sim-losses]")
    check(
        "6 impact",
        "every smaller delivery is listed with both quantities",
        want["smaller_deliveries"] and all(f"{x['supply']} to {x['location']}: {x['before']:,} → {x['after']:,}" in losses for x in want["smaller_deliveries"]),
        len(want["smaller_deliveries"]),
    )
    check("7 plan", "a replenishment response is given for the disruption", "Dispatch first under this scenario" in text("[data-testid=response-list]"))
    with pg.expect_download() as d:
        pg.click("[data-testid=planning-report]")
    html = pathlib.Path(d.value.path()).read_text(encoding="utf-8")
    check(
        "9 report",
        "the report downloads with the scenario, shortages, plan and limits",
        all(
            x in html
            for x in ("Depots out of use: Depot_A", "Closed routes: R08", "Expected shortages", "Replenishment plan", "has not been tested on real demand")
        ),
        len(html),
    )
    for w, h in ((1440, 900), (768, 1024), (390, 844)):
        pg.set_viewport_size({"width": w, "height": h})
        pg.wait_for_timeout(300)
        over = pg.evaluate("document.documentElement.scrollWidth - innerWidth")
        pg.screenshot(path=str(SHOTS / f"simulation_{w}.png"), full_page=True)
        check("sizes", f"simulation has no sideways scroll at {w}x{h}", over <= 0, over)
    pg.set_viewport_size({"width": 1440, "height": 900})
    cut = pg.locator('[aria-label="All figures before and after"]').evaluate("e => e.scrollWidth - e.clientWidth")
    check("sizes", "the figures table is not cut off at 1440x900", cut <= 0, cut)
    pg.click('button:has-text("Apply to all screens")')
    pg.wait_for_selector("[data-testid=scenario-banner]")
    check(
        "5 disruption",
        "the applied disruption is named on every screen",
        "closed R08" in text("[data-testid=scenario-banner]") and "out of use Depot_A" in text("[data-testid=scenario-banner]"),
    )
    pg.goto(URL + "/map?loc=Base_04&scenario=d0-w0-r0-v1~xR08~yDepot_A")
    pg.wait_for_selector("[data-testid=no-feasible-route]")
    check(
        "5 disruption",
        "a shared link keeps the disruption and the map says why no route is left",
        "depot out of use" in text("[data-testid=no-feasible-route]").lower() and "Closed" in pg.inner_text("main"),
        text("[data-testid=no-feasible-route]"),
    )

    # one plan on every screen, closed routes drawn as closed, cut-off bases announced
    for q, sc in (("", ""), ("closed_routes=R07", "&scenario=d0-w0-r0-v1~xR07")):
        for base in ("Base_02", "Base_04", "Base_05"):
            i = api(f"/api/locations/{base}?{q}")["insight"]
            plan = next(r for r in api(f"/api/allocation?{q}")["rows"] if r["location"] == base and r["supply"] == i["supply"])
            pg.goto(URL + f"/map?loc={base}{sc}")
            pg.wait_for_selector("text=Dispatch plan sends")
            main = pg.inner_text("main")
            check(
                "7 plan",
                f"the map advice for {i['supply']} at {base} is the dispatch plan{' with R07 closed' if q else ''}",
                plan["legs"] == i["legs"]
                and all(f"{g['vehicle']} from {g['depot']} on {g['route']}" in main for g in plan["legs"])
                and (plan["legs"] or "sends nothing" in main or "No route can serve" in main),
                [(g["vehicle"], g["route"], g["quantity"]) for g in plan["legs"]],
            )
    pg.wait_for_selector(".route-label")
    check(
        "5 disruption",
        "the map draws the closed route as closed",
        "✕ R07" in pg.locator(".route-label").all_inner_texts(),
        pg.locator(".route-label").all_inner_texts(),
    )
    pg.wait_for_timeout(1500)
    pg.screenshot(path=str(SHOTS / "map_R07_closed.png"))
    pg.goto(URL + "/dashboard?scenario=d0-w0-r0-v1~xR07")
    pg.wait_for_selector("[data-testid=cut-off]")
    check(
        "6 impact",
        "the dashboard announces the base that is cut off",
        "Base_05 (R07 closed) is cut off" in text("[data-testid=cut-off]"),
        text("[data-testid=cut-off]"),
    )
    pg.wait_for_timeout(1500)
    pg.screenshot(path=str(SHOTS / "dashboard_R07_closed.png"))
    pg.goto(URL + "/dashboard")
    pg.wait_for_selector("[data-testid=risk-matrix]")
    check("6 impact", "no base is announced as cut off in the baseline", pg.locator("[data-testid=cut-off]").count() == 0)

    login(pg)
    pg.goto(URL + "/simulation")
    pg.wait_for_selector("[data-testid=closed_depots] button")
    for preset in ("Supply 3 days late", "Severe weather"):
        pg.click(f'[data-testid=sim-presets] button:has-text("{preset}")')
        with pg.expect_response(lambda r: r.url.endswith("/api/simulation/run")) as r:
            pg.click('button:has-text("Run simulation")')
        check("8 compare", f'an operator saves "{preset}"', r.value.ok)
    runs = api("/api/simulation/runs?limit=2")
    pg.wait_for_selector(f'[data-testid=cmp-a] option[value="{runs[0]["id"]}"]', state="attached")
    pg.select_option("[data-testid=cmp-a]", str(runs[1]["id"]))
    pg.select_option("[data-testid=cmp-b]", str(runs[0]["id"]))
    pg.wait_for_selector("[data-testid=cmp-result] table")
    check(
        "8 compare",
        "two scenarios are compared side by side from the same baseline",
        "Both runs start from the same baseline" in text("[data-testid=cmp-result]"),
    )
    pg.goto("data:text/html,<p>")
    pg.set_content(html)
    pg.screenshot(path=str(SHOTS / "report.png"), full_page=True)
    check("page", "no script error during the whole path", not errors, errors[:3])
    b.close()
failed = len(rep.failed)
print("FAILED" if failed else "ALL PASSED", failed)
sys.exit(rep.exit_code())
