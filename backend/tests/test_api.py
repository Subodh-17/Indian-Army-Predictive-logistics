"""Integration tests: FastAPI + PostgreSQL/PostGIS (skipped automatically if the database is unreachable)."""

import pytest

pytestmark = pytest.mark.db


def test_health(client):
    r = client.get("/api/health").json()
    assert r["status"] == "ok" and r["database"]["connected"] and r["database"]["postgis"].startswith("3.")
    assert r["database"]["counts"]["consumption"] >= 5500 and r["simulated_iot"] is True
    assert "fictional" in r["data_notice"] and "not operational records" in r["data_notice"]


def test_locations_routes_vehicles(client):
    locs = client.get("/api/locations").json()
    assert sum(l["kind"] == "DEPOT" for l in locs) == 3 and sum(l["kind"] == "FORWARD" for l in locs) == 5
    assert client.get("/api/locations/Base_04").json()["location"]["status"] == "CRITICAL"
    routes = client.get("/api/routes").json()
    assert len(routes) == 8 and all(len(r["coordinates"]) >= 3 and r["geo_length_km"] > 0 for r in routes)
    assert len(client.get("/api/vehicles").json()) == 8


def test_inventory_filters(client):
    all_ = client.get("/api/inventory").json()
    assert len(all_) == 50
    crit = client.get("/api/inventory", params={"risk": "CRITICAL"}).json()
    assert crit and all(i["status"] == "CRITICAL" for i in crit) and len(crit) < len(all_)
    one = client.get("/api/inventory", params={"location": "Base_04", "supply": "Medical"}).json()
    assert len(one) == 1 and one[0]["days_left"] == pytest.approx(2.8, abs=0.05)
    assert client.get("/api/inventory", params={"risk": "BAD"}).status_code == 422


def test_forecast_horizons_and_filters(client):
    for h in (7, 14, 30):
        f = client.get("/api/forecast", params={"horizon": h}).json()
        assert len(f["forecast"]) == h and f["backtest"]["mape"] < 10 and 0 <= f["confidence"]["value"] <= 100
    a = client.get("/api/forecast", params={"location": "Base_04", "supply": "Medical"}).json()
    b = client.get("/api/forecast").json()
    assert a["totals"]["d14"] < b["totals"]["d14"]


def test_route_comparison_selects_with_reason(client):
    c = client.get("/api/routes/compare", params={"destination": "Base_04"}).json()
    assert c["selected"] == "R03" and len(c["routes"]) == 2 and "lowest combined score" in c["reason"]
    assert client.get("/api/routes/compare", params={"destination": "Nope"}).status_code == 404


def test_priority_allocation_insights(client):
    p = client.get("/api/priority").json()
    assert len(p) == 13 and p[0]["score"] >= p[-1]["score"]
    a = client.get("/api/allocation").json()
    assert a["allocated"] <= a["fleet_capacity"] and a["allocated"] + a["unmet"] == a["total_need"]
    i = client.get("/api/insights").json()
    assert i["top"]["source"] and i["top"]["reason"] and i["why_at_risk"]


def test_scenario_query_changes_results(client):
    base = client.get("/api/dashboard").json()["kpis"]
    stress = client.get("/api/dashboard", params={"demand": 0.3, "weather": 1, "road": 1, "vehicles": 0.6}).json()
    assert stress["kpis"]["risk_index"] > base["risk_index"] and stress["scenario_active"]


def test_simulation_endpoint_persists_run(client):
    body = {"demand_increase": 0.3, "weather_severity": 1, "road_degradation": 1, "vehicle_availability": 0.6}
    out = client.post("/api/simulation/run", json=body).json()
    assert out["after"]["overall_risk_index"] > out["before"]["overall_risk_index"] and out["run_id"] > 0
    assert client.get("/api/simulation/runs").json()[0]["id"] == out["run_id"]
    assert client.post("/api/simulation/run", json={"demand_increase": 0.9}).status_code == 422


def test_iot_update_flows_to_inventory_dashboard_and_alerts(client):
    before = client.get("/api/dashboard").json()["kpis"]["critical_shortages"]
    body = {"device_id": "ESP32-SIM-01", "tag_id": "RFID-SIM-4001", "event_type": "RECEIVE", "location_id": "Base_04", "supply_id": "Medical", "quantity": 2000}
    r = client.post("/api/iot/update", json=body).json()
    assert r["simulated"] and r["stock_after"] == r["stock_before"] + 2000 and r["item"]["status"] == "NORMAL"
    inv = client.get("/api/inventory", params={"location": "Base_04", "supply": "Medical"}).json()[0]
    assert inv["stock"] == r["stock_after"] and inv["status"] == "NORMAL"
    assert client.get("/api/dashboard").json()["kpis"]["critical_shortages"] == before - 1
    alerts = client.get("/api/alerts").json()
    assert alerts["source"] == "database" and not any(a["location"] == "Base_04" and a["supply"] == "Medical" for a in alerts["alerts"])
    ev = client.get("/api/iot/events").json()[0]
    assert ev["simulated"] and ev["stock_after"] == r["stock_after"]
    assert client.post("/api/iot/update", json={**body, "location_id": "Nowhere"}).status_code == 404
    assert client.post("/api/iot/update", json={**body, "event_type": "BAD"}).status_code == 422
    assert client.post("/api/iot/update", json={**body, "quantity": 0}).status_code == 422
    client.post("/api/iot/reset")
    assert client.get("/api/dashboard").json()["kpis"]["critical_shortages"] == before


def test_iot_simulator_endpoint(client):
    out = client.post("/api/iot/simulate", json={"count": 3}).json()
    assert out["generated"] == 3 and all(e["simulated"] for e in out["events"])
    client.post("/api/iot/reset")


def test_scenario_forecast_chart_uses_the_same_demand_as_the_inventory_engine(client):
    """The chart used to scale by the demand setting only and ignored the weather effect the inventory figures include."""

    def next7(q):
        pts = [p["forecast"] for p in client.get("/api/dashboard" + q).json()["forecast_chart"] if p["actual"] is None]
        return sum(pts[:7]) / 7

    def daily_use(q):
        return sum(i["daily_use"] for i in client.get("/api/inventory" + q).json())

    for q in ("", "?weather=1", "?demand=0.3&weather=0.6"):
        assert abs(next7(q) - daily_use(q)) < 1.0, q


def test_simulator_seed_keeps_changing_after_200_events(client, monkeypatch):
    from app.routers import iot

    seeds = []
    monkeypatch.setattr(iot.iot_svc, "generate_events", lambda res, alloc, n, seed: seeds.append(seed) or [])
    for count in (200, 201):
        monkeypatch.setattr(iot.repo, "count_iot_events", lambda db, c=count: c)
        assert client.post("/api/iot/simulate", json={"count": 1}).status_code == 200
    assert seeds == [1200, 1201]


def test_dashboard_never_proposes_a_closed_corridor(client):
    """The only corridor to Base_05 is closed; its decisions must carry no route."""
    s = client.get("/api/dashboard/summary?closed_routes=R07&limit=20").json()
    base5 = [d for d in s["decisions"] if d["location"] == "Base_05"]
    assert base5 and all(d["route_id"] is None and d["eta_h"] is None and d["depot"] is None and d["unmet_reason"] == "NO FEASIBLE ROUTE" for d in base5)
    assert s["transport"]["unmet_units"] > s["transport"]["short_units"]  # the closure strands need the pooled fleet figure hides
    assert "scenario_now" in s["freshness"] and s["freshness"]["scenario_now"]


def test_priority_and_allocation_endpoints_handle_closed_corridors(client):
    """R-01 & R-05: /api/priority and /api/allocation must not expose closed corridors as usable."""
    prio = [p for p in client.get("/api/priority?closed_routes=R07").json() if p["location"] == "Base_05"]
    assert prio and all(p["best_route"] is None and p["route_feasible"] is False for p in prio)
    alloc = [r for r in client.get("/api/allocation?closed_routes=R07").json()["rows"] if r["location"] == "Base_05"]
    assert alloc and all(r["route_feasible"] is False and r["lead_days"] is None and r["theoretical_lead_days"] > 1.0 for r in alloc)
    inv = [i for i in client.get("/api/inventory?closed_routes=R07").json() if i["location"] == "Base_05"]
    assert inv and all(i["route_feasible"] is False and i["lead_days"] is None and i["theoretical_lead_days"] > 1.0 for i in inv)


DATA_ENDPOINTS = [
    "/api/dashboard",
    "/api/dashboard/summary",
    "/api/inventory",
    "/api/alerts",
    "/api/priority",
    "/api/allocation",
    "/api/insights",
    "/api/locations",
    "/api/locations/Base_01",
    "/api/routes",
    "/api/forecast",
]


@pytest.fixture()
def edit_db(client):
    """Change stored rows for one test, rebuild the derived tables, and put everything back afterwards."""
    from sqlalchemy import inspect, select
    from app import models as m, repository as repo
    from app.database import SessionLocal

    saved = []

    def rebuild(db):
        repo.ensure_forecasts(db, force=True)
        repo.persist_baseline(db)

    def edit(*changes):
        with SessionLocal() as db:
            for model, where, values in changes:
                for row in db.scalars(select(model).where(*where)):
                    saved.append((model, inspect(row).identity, {k: getattr(row, k) for k in values}))
                    for k, v in values.items():
                        setattr(row, k, v)
            db.commit()
            rebuild(db)

    yield m, edit
    with SessionLocal() as db:
        for model, pk, old in reversed(saved):
            row = db.get(model, pk)
            for k, v in old.items():
                setattr(row, k, v)
        db.commit()
        rebuild(db)


@pytest.mark.parametrize("idle_from", [0, 52, 104], ids=["never used", "idle 60 days", "idle 8 days"])
def test_an_unused_item_below_safety_breaks_no_endpoint(client, edit_db, idle_from):
    from sqlalchemy import text
    from app.database import SessionLocal

    m, edit = edit_db
    food = lambda t: [t.location_id == "Base_01", t.supply_id == "Food"]
    edit(
        (m.InventoryRow, food(m.InventoryRow), {"stock": 10}),
        (m.ConsumptionRow, [*food(m.ConsumptionRow), m.ConsumptionRow.day_index >= idle_from], {"quantity": 0}),
    )
    for path in DATA_ENDPOINTS:
        r = client.get(path)
        assert r.status_code == 200, (path, r.text)
    with SessionLocal() as db:  # older releases read this column without a guard, so it must stay a finite number
        assert db.scalar(text("SELECT max(days_cover) FROM alerts")) <= 365
    if idle_from == 0:
        alert = next(a for a in client.get("/api/alerts").json()["alerts"] if (a["location"], a["supply"]) == ("Base_01", "Food"))
        assert alert["days_cover"] is None and alert["stockout_date"] is None
        assert client.get("/api/locations/Base_01").json()["items"][-1]["supply"] == "Food"


def test_a_very_large_stock_count_does_not_distort_cover(client):
    ev = {"device_id": "TEST-GW", "tag_id": "TEST-TAG", "event_type": "COUNT", "location_id": "Base_01", "supply_id": "Food", "quantity": 1_000_000}
    try:
        assert client.post("/api/iot/update", json=ev).status_code == 200
        assert all(client.get(p).status_code == 200 for p in DATA_ENDPOINTS)
        food = client.get("/api/inventory", params={"location": "Base_01", "supply": "Food"}).json()[0]
        assert food["days_left"] is None and food["stockout_date"] is None
    finally:
        client.post("/api/iot/reset")


def test_alerts_and_insights_never_give_a_lead_time_without_a_route(client, edit_db):
    """Both the scenario path (closed corridor) and the stored baseline path (no vehicle available at the only depot)."""

    def check(qs):
        rows = [a for a in client.get("/api/alerts" + qs).json()["alerts"] if a["location"] == "Base_05"]
        rows += [i for i in client.get("/api/insights" + qs).json()["dispatch"] if i["location"] == "Base_05"]
        rows += [i for w in client.get("/api/insights" + qs).json()["why_at_risk"] if w["location"] == "Base_05" for i in w["items"]]
        assert rows and all(r["lead_days"] is None and r["route_feasible"] is False and r["theoretical_lead_days"] > 1 for r in rows)

    check("?closed_routes=R07")
    assert all(a["route_feasible"] and a["lead_days"] == a["theoretical_lead_days"] for a in client.get("/api/alerts").json()["alerts"])
    m, edit = edit_db
    depots = {r["depot"] for r in client.get("/api/routes").json() if r["destination"] == "Base_05"}
    edit((m.VehicleRow, [m.VehicleRow.depot_id.in_(depots)], {"available": False}))
    body = client.get("/api/alerts").json()
    assert body["source"] == "database"
    check("")


def test_scenario_date_and_forecast_age_are_separate_facts(client):
    from datetime import datetime, timedelta, timezone

    f = client.get("/api/dashboard/summary").json()["freshness"]
    assert f["scenario_now"] == client.get("/api/health").json()["scenario_now"] == "2026-06-19T06:00:00+00:00"
    assert abs(datetime.now(timezone.utc) - datetime.fromisoformat(f["forecasts_generated_at"])) < timedelta(hours=1)  # real time, not scenario time


def test_anyone_can_preview_a_simulation_and_nothing_is_saved(client, anon_client):
    q = {"demand": 0.3, "weather": 1, "road": 1, "vehicles": 0.6}
    runs = anon_client.get("/api/simulation/runs?limit=100").json()
    r = anon_client.get("/api/simulation/preview", params=q)
    assert r.status_code == 200, r.text
    saved = client.post("/api/simulation/run", json={"demand_increase": 0.3, "weather_severity": 1, "road_degradation": 1, "vehicle_availability": 0.6}).json()
    assert r.json()["run_id"] is None and {**r.json(), "run_id": 0} == {**saved, "run_id": 0}
    assert len(anon_client.get("/api/simulation/runs?limit=100").json()) == min(100, len(runs) + 1), "only the operator's run was stored"
    assert anon_client.get("/api/simulation/preview", params={"demand": 0.9}).status_code == 422
    for bad in ("demand=nan", "demand=inf", "demand=-0.1", "weather=1.5", "road=2", "vehicles=0.1"):
        assert anon_client.get(f"/api/simulation/preview?{bad}").status_code == 422, bad
