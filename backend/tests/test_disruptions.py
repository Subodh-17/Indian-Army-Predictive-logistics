"""Closed routes, depots out of use, supply delay, uneven stock, vehicle use and the planning report."""

from dataclasses import replace

import pytest

from app.serializers import route_dict, vehicle_use
from app.services import engine, report, simulation
from app.services.allocation import allocate
from app.services.balance import uneven_stock
from app.services.domain import Params
from app.services.status import engine_status


def plan(snap, p):
    res = engine.compute(snap, p)
    return res, allocate(res, snap)


def test_a_closed_route_carries_nothing_and_is_reported_closed(snap):
    res, a = plan(snap, Params(closed_routes=("R03",)))
    assert "R03" not in {g.route for r in a.rows for g in r.legs} and "R03" in {g.route for r in plan(snap, Params())[1].rows for g in r.legs}
    d = route_dict(res.route("R03"), res)
    assert not d["feasible"] and d["blocked_reason"] == "ROUTE CLOSED"


def test_the_explanation_of_a_closed_route_matches_the_plan(snap):
    out = simulation.run(snap, Params(closed_routes=("R03",)))
    text = " ".join(out["explanation"])
    assert "Supplies now travel to Base_04 by R08 only" in text and "No usable route is left" not in text
    assert out["after"]["unmet_items"] < out["before"]["unmet_items"] and "at the cost of the smaller deliveries" in text
    assert {r["id"] for r in out["routes"] if r["blocked_reason"]} == {"R03"}
    both = " ".join(simulation.run(snap, Params(closed_routes=("R03", "R08")))["explanation"])
    assert "No usable route is left to Base_04" in both and "now travel to" not in both


def test_losing_a_route_or_depot_never_looks_harmless(snap):
    base = engine.compute(snap, Params())
    for p in (Params(closed_routes=("R03",)), Params(closed_routes=("R08",)), Params(closed_depots=("Depot_B",))):
        out = simulation.run(snap, p)
        lost = {(x["location"], x["supply"]) for x in out["smaller_deliveries"]}
        assert ("Base_04", "Water") in lost and "Water to Base_04" in " ".join(out["explanation"])
        assert all(x["after"] < x["before"] for x in out["smaller_deliveries"])
    every = tuple(r.id for r in snap.routes)
    assert engine.compute(snap, Params(closed_routes=every)).risk_index > base.risk_index
    harsh = dict(demand=0.2, weather=0.6, road=0.5)
    one, two = (engine.compute(snap, Params(**harsh, closed_routes=r)) for r in (("R03",), ("R03", "R08")))
    assert two.risk_index >= one.risk_index and two.need >= one.need
    assert not simulation.run(snap, Params())["smaller_deliveries"]


def test_only_bases_that_used_the_closed_route_are_sent_another_way(snap):
    assert "now travel to" not in " ".join(simulation.run(snap, Params(closed_routes=("R01",)))["explanation"])
    text = " ".join(simulation.run(snap, Params(weather=0.5, closed_routes=("R08",)))["explanation"])
    assert "R08 loses the most time" not in text and "loses the most time" in text


def test_a_long_delay_names_the_needs_that_run_out_first(snap):
    out = simulation.run(snap, Params(delay_days=3))
    assert out["after"]["out_before_delivery"] > out["before"]["out_before_delivery"]
    assert "run out before a delivery can arrive" in " ".join(out["explanation"])
    cut = simulation.run(snap, Params(delay_days=3, closed_routes=()))["after"]
    assert cut["unreachable_needs"] == 0
    cut = simulation.run(snap, Params(delay_days=3, closed_routes=tuple(r.id for r in snap.routes)))
    assert (
        cut["after"]["out_before_delivery"] == cut["after"]["unreachable_needs"] == cut["after"]["needs"]
        and "no usable route)" in " ".join(cut["explanation"])
        and "d to resupply" not in " ".join(cut["explanation"])
    )
    late = engine.compute(snap, Params(delay_days=7))
    for i in late.items:  # nothing is added for use that could not happen
        assert i.qty <= i.safety + i.dem * 5 + 50


def test_a_lost_depot_takes_its_stock_vehicles_and_routes(snap):
    res, a = plan(snap, Params(closed_depots=("Depot_A",)))
    assert all(cap == 0 for d, cap in res.vehicles_eff.values() if d == "Depot_A")
    assert all(g.depot != "Depot_A" for r in a.rows for g in r.legs)
    assert {route_dict(e, res)["blocked_reason"] for e in res.routes if e.depot_id == "Depot_A"} == {"DEPOT OUT OF USE"}
    cut_off = [r for r in a.rows if r.prio.item.location_id == "Base_03"]  # Depot_A is its only supplier
    assert cut_off and all(r.allocated == 0 and r.unmet_reason == "NO FEASIBLE ROUTE" for r in cut_off)
    assert any("No usable route is left to Base_03" in x for x in simulation.run(snap, Params(closed_depots=("Depot_A",)))["explanation"])


def test_a_supply_delay_lengthens_every_lead_time_by_exactly_that_much(snap):
    base, late = engine.compute(snap, Params()), engine.compute(snap, Params(delay_days=3))
    assert all(b.lead - a.lead == pytest.approx(3) for a, b in zip(base.items, late.items, strict=True))
    assert late.n_critical > base.n_critical and late.need > base.need


def test_plans_stay_within_vehicle_and_depot_limits_under_disruption(snap):
    for p in (
        Params(closed_routes=("R03",)),
        Params(closed_depots=("Depot_B",)),
        Params(delay_days=7),
        Params(0.5, 1, 1, 0.5, ("R01", "R08"), ("Depot_C",), 7),
    ):
        res, a = plan(snap, p)
        for v in vehicle_use(a, res):
            assert v["loaded"] <= v["capacity"] and (v["used_pct"] is None) == (v["capacity"] == 0)
        assert min(a.depot_stock_after.values()) >= 0
        assert sum(v["loaded"] for v in vehicle_use(a, res)) == a.used


def test_spare_stock_is_only_what_a_base_holds_above_its_own_target(snap):
    res = engine.compute(snap, Params())
    rows = uneven_stock(res)
    assert rows
    items = {(i.location_id, i.supply_id): i for i in res.items}
    for r in rows:
        assert r["coverable"] == min(r["need"], r["spare_total"]) > 0
        for s in r["spare"]:
            i = items[s["location"], r["supply"]]
            left = i.stock - s["quantity"]
            assert i.status == "NORMAL" and left >= i.safety + i.dem * (i.lead + 5)
    assert not {s["location"] for r in rows for s in r["spare"]} & {i.location_id for i in res.items if i.supply_id == r["supply"] and i.qty}


def test_a_base_that_no_route_reaches_spares_nothing(snap):
    givers = lambda res: {(s["location"], r["supply"]) for r in uneven_stock(res) for s in r["spare"]}
    open_res = engine.compute(snap, Params())
    base = sorted(givers(open_res))[0][0]
    cut = engine.compute(snap, Params(closed_routes=tuple(r.id for r in open_res.routes_to(base))))
    assert any(i.status == "NORMAL" and i.stock > i.safety + i.dem * (i.lead + 5) + 50 for i in cut.items if i.location_id == base)
    assert base not in {b for b, _ in givers(cut)} and givers(cut)


def test_a_route_without_a_vehicle_raises_the_risk_index_like_a_closed_one(snap):
    depot = "Depot_A"
    idle = replace(snap, vehicles=[replace(v, available=False) if v.depot_id == depot else v for v in snap.vehicles])
    none, shut = engine.compute(idle, Params()), engine.compute(snap, Params(closed_depots=(depot,)))
    assert none.risk_index == shut.risk_index > engine.compute(snap, Params()).risk_index


def test_lost_capacity_is_not_blamed_on_fleet_availability_alone(snap):
    said = lambda **p: [x for x in simulation.run(snap, Params(**p))["explanation"] if "Fleet availability" in x or "out of use" in x]
    fleet, depot = said(vehicles=0.8, closed_depots=("Depot_A",))
    assert fleet == "Fleet availability 80% reduces what every available vehicle can carry."
    assert "Depot_A out of use: its stock" in depot and "routes are lost. Together with the lower fleet availability, fleet capacity falls from" in depot
    assert "in total from" in said(vehicles=0.8)[0]
    assert (
        "Depot_A, Depot_B out of use: their stock" in said(closed_depots=("Depot_A", "Depot_B"))[0]
        and "lost. Fleet capacity falls" in said(closed_depots=("Depot_A",))[0]
    )


def test_the_report_gives_no_arrival_time_for_a_route_that_cannot_be_used(snap):
    p = Params(closed_routes=("R03",))
    res, a = plan(snap, p)
    html = lambda uneven: report.build(res, a, simulation.run(snap, p), vehicle_use(a, res), uneven, "statistical")
    r = res.route("R03")
    assert f"<td>R03</td><td>{r.depot_id}</td><td>{r.dest_id}</td><td>—</td><td>—</td><td>Route closed</td>" in html([])
    assert "default-src 'none'; style-src 'unsafe-inline'" in html([]) and "<script" not in html([])
    assert "no roads between bases" in html(uneven_stock(res)) and "no roads between bases" not in html([])


def test_the_report_holds_the_plan_and_escapes_its_values(snap):
    bad = replace(snap, routes=[replace(r, id="<b>x</b>") if r.id == "R05" else r for r in snap.routes])
    p = Params(closed_routes=("R03",), delay_days=2)
    res, a = plan(bad, p)
    html = report.build(res, a, simulation.run(bad, p), vehicle_use(a, res), uneven_stock(res), "statistical")
    assert "<b>x" not in html and "&lt;b&gt;x" in html
    assert "Closed routes: R03" in html and "Supply delay 2 days" in html and "What the disruption changes" in html
    for r in a.rows:
        assert f"<td>{r.prio.item.location_id}</td><td>{r.prio.item.supply_id}</td>" in html
    assert "available on" not in html  # the plan's own reasons, not the stand-alone advice
    base_res, base_a = plan(snap, Params())
    assert "What the disruption changes" not in report.build(base_res, base_a, simulation.run(snap, Params()), [], [], "statistical")


# ---------------- API (needs the test database)
def test_api_applies_disruptions_and_rejects_unknown_ids(anon_client):
    base = anon_client.get("/api/allocation").json()
    shut = anon_client.get("/api/allocation", params={"closed_depots": "Depot_A"}).json()
    again = anon_client.get("/api/allocation").json()
    assert shut["fleet_capacity"] < base["fleet_capacity"] and again == base  # the cache keeps the two scenarios apart
    assert base["uneven_stock"] and {v["vehicle"] for v in base["vehicle_use"]} == {f"V00{n}" for n in range(1, 9)}
    for q in ({"closed_routes": "R99"}, {"closed_depots": "Base_01"}, {"closed_routes": "R01;drop"}, {"delay_days": 8}):
        assert anon_client.get("/api/allocation", params=q).status_code == 422, q
        assert anon_client.get("/api/simulation/preview", params=q).status_code == 422, q


def test_api_serves_the_report_as_a_download(anon_client):
    r = anon_client.get("/api/report", params={"closed_routes": "R03"})
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"] and r.headers["content-type"].startswith("text/html")
    assert "Closed routes: R03" in r.text and "Fictional scenario" in r.text


def test_operator_can_save_and_compare_a_disruption(operator_client):
    ids = [operator_client.post("/api/simulation/run", json=b).json()["run_id"] for b in ({}, {"closed_depots": ["Depot_A"], "delay_days": 1})]
    out = operator_client.get("/api/simulation/compare", params={"a": ids[0], "b": ids[1]}).json()
    assert out["same_baseline"] and out["b"]["params"]["closed_depots"] == ["Depot_A"]
    assert (
        {m["metric"]: m["better"] for m in out["metrics"]}["critical_below_minimum"]
        == {m["metric"]: m["better"] for m in out["metrics"]}["smaller_deliveries"]
        == "a"
    )
    assert operator_client.post("/api/simulation/run", json={"closed_routes": ["R99"]}).status_code == 422


# ---------------- one plan on every screen
def test_the_advice_for_an_item_is_what_the_dispatch_plan_does(snap):
    from app.serializers import insight_dict, legs_dict

    sent = unsent = 0
    for p in (
        Params(),
        Params(demand=0.5),
        Params(vehicles=0.5),
        Params(weather=1),
        Params(road=1),
        Params(closed_routes=("R07",)),
        Params(closed_depots=("Depot_A",)),
        Params(0.5, 1, 1, 0.5),
    ):
        res, a = plan(snap, p)
        rows = {(r.prio.item.location_id, r.prio.item.supply_id): r for r in a.rows}
        for i in res.items:
            d, row = insight_dict(i, res, a), rows.get((i.location_id, i.supply_id))
            assert d["legs"] == legs_dict(row) and d["allocated"] == (row.allocated if row else 0) and d["unmet"] == (row.unmet if row else 0)
            if d["legs"]:
                sent += 1
                assert (d["source"], d["vehicle"], d["route"]) in {(g["depot"], g["vehicle"], g["route"]) for g in d["legs"]}
                assert (
                    all(g["vehicle"] in d["reason"] and g["route"] in d["reason"] for g in d["legs"])
                    and f"sends {row.allocated:,} of {row.need:,}" in d["reason"]
                )
            else:
                unsent += row is not None
                assert d["source"] is d["vehicle"] is d["route"] is None and not any(v.id in d["reason"] for v in snap.vehicles)
    assert sent and unsent


def test_the_map_the_dashboard_and_the_plan_give_the_same_dispatch(client):
    for qs in ("", "?closed_routes=R07", "?vehicles=0.5"):
        rows = {(r["location"], r["supply"]): r for r in client.get("/api/allocation" + qs).json()["rows"]}
        for d in client.get("/api/dashboard/summary" + qs + ("&" if qs else "?") + "limit=20").json()["decisions"]:
            assert d["legs"] == rows[d["location"], d["supply"]]["legs"]
        seen = [client.get(f"/api/locations/Base_0{n}{qs}").json()["insight"] for n in range(1, 6)]
        seen += client.get("/api/insights" + qs).json()["dispatch"]
        assert any(seen)
        for n in range(1, 6):
            used = {g["route"] for (base, _), r in rows.items() if base == f"Base_0{n}" for g in r["legs"]}
            assert set(client.get(f"/api/routes/compare{qs}{'&' if qs else '?'}destination=Base_0{n}").json()["plan_routes"]) == used
        for i in filter(None, seen):
            assert i["legs"] == rows[i["location"], i["supply"]]["legs"] and i["allocated"] == rows[i["location"], i["supply"]]["allocated"]


def test_the_explanation_names_the_route_that_the_weather_closes(snap):
    said = lambda **k: [x for x in simulation.run(snap, Params(**k))["explanation"] if x.startswith("Closed by the weather")]
    assert said(weather=1.0) == ["Closed by the weather: R07."]
    assert said() == said(weather=1.0, closed_routes=("R07",)) == []  # named once, under the cause the user chose


def test_a_cut_off_base_is_not_reported_as_a_failed_engine(snap):
    base, cut = engine.compute(snap, Params()), engine.compute(snap, Params(closed_depots=("Depot_A",)))
    row = next(e for e in engine_status(snap, cut, base, 0, 0) if e["engine"] == "Recommendation Engine")
    assert row["ok"] and row["detail"].endswith("without a usable route")
