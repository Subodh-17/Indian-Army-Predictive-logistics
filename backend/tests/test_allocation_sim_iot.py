import json
import pathlib
from dataclasses import replace

import pytest

from app.services import engine, iot, priority, simulation
from app.services.allocation import allocate
from app.services.domain import Params, Snapshot

GOLD = json.loads((pathlib.Path(__file__).parent / "golden_v3.json").read_text())


# ---------------- vehicle capacity
def test_effective_capacity_scales_with_availability_and_skips_unavailable(snap):
    base = engine.compute(snap, Params())
    half = engine.compute(snap, Params(vehicles=0.5))
    assert base.capacity == 34000  # V008 (3,500) is in maintenance
    assert base.vehicles_eff["V008"][1] == 0
    assert half.capacity == pytest.approx(17000, abs=10)
    assert half.deficit > base.deficit


# ---------------- v3 parity (golden values produced by running the original v3 JavaScript)
# v3 is still the reference without a weather setting. Its other two scenarios added the weather change to a forecast that already
# contained the outlook, so their demand was too high; the engine's own numbers are pinned here instead (routes and capacity still match v3).
@pytest.mark.parametrize("k, plan", [(0, None), (1, (11, 5, 4, 68050, 90, 241937)), (2, (16, 4, 4, 95000, 100, 287213))])
def test_engine_matches_v3_golden_scenarios(snap, k, plan):
    s = GOLD["scenarios"][k]
    p = s["p"]
    r = engine.compute(snap, Params(p["d"], p["w"], p["r"], p["v"]))
    assert (r.n_critical, r.n_warning, r.shortage_locations, r.need, r.risk_index, r.short_total) == (
        plan or (s["crit"], s["warn"], s["sloc"], s["need"], s["risk"], s["short"])
    )
    assert r.capacity == s["cap"] and r.deficit == r.need - r.capacity
    assert r.avg_route_risk == pytest.approx(s["ar"], abs=1e-9) and r.mean_delay == pytest.approx(s["delay"], abs=1e-9)


def test_weather_setting_is_counted_once(snap):
    """The forecast already holds each day's outlook; the setting may only add the step from that day to the scenario."""
    s = replace(snap, weather=[0.5] * len(snap.weather))
    # sensitivity 1: (1 + .6 * .9) / (1 + .6 * .5) at the top setting, half the step in between
    assert engine.weather_scale(s, (100.0,) * 30, 1.0, 1.0) == pytest.approx(1.54 / 1.30)
    assert engine.weather_scale(s, (100.0,) * 30, 1.0, 0.5) == pytest.approx(1.42 / 1.30)
    assert engine.weather_scale(s, (100.0,) * 30, 0.0, 1.0) == 1.0 and engine.weather_scale(s, (0.0,) * 30, 1.0, 1.0) == 1.0
    assert engine.weather_scale(snap, snap.positions[0].fut, 1.0, 0.0) == 1.0
    # a day already worse than the top setting stays as it is: a storm never lowers demand
    assert engine.weather_scale(replace(snap, weather=[0.97] * len(snap.weather)), (100.0,) * 30, 1.0, 1.0) == 1.0
    lift = [engine.compute(snap, Params(weather=w)).items[2].scale for w in (0, 0.25, 0.5, 0.75, 1)]
    assert lift == sorted(lift) and lift[-1] < 1.1  # the outlook averages 0.63, so 0.9 is a small step


def test_baseline_headline_case_matches_v3(snap):
    r = engine.compute(snap, Params())
    i = next(i for i in r.items if i.location_id == "Base_04" and i.supply_id == "Medical")
    assert i.days == pytest.approx(2.8, abs=0.01) and i.status == "CRITICAL"


# ---------------- priority
def test_priority_sorted_scores_in_range_and_only_at_risk(snap):
    r = engine.compute(snap, Params())
    p = priority.prioritise(r)
    assert len(p) == r.n_critical + r.n_warning
    assert [x.score for x in p] == sorted((x.score for x in p), reverse=True)
    assert all(0 <= x.score <= 100 for x in p)
    assert sum(priority.WEIGHTS.values()) == pytest.approx(1.0)


def test_priority_rises_when_transport_is_lost(snap):
    base = {(p.item.location_id, p.item.supply_id): p.score for p in priority.prioritise(engine.compute(snap, Params()))}
    worse = {(p.item.location_id, p.item.supply_id): p.score for p in priority.prioritise(engine.compute(snap, Params(vehicles=0.5, weather=0.8)))}
    common = set(base) & set(worse)
    assert common and sum(worse[k] for k in common) > sum(base[k] for k in common)


# ---------------- allocation
def test_allocation_never_exceeds_vehicle_capacity_or_need(snap):
    for p in (Params(), Params(0.3, 1, 1, 0.6), Params(0.5, 0.5, 0.5, 0.5)):
        r = engine.compute(snap, p)
        a = allocate(r, snap)
        per_vehicle = {}
        for row in a.rows:
            assert row.allocated + row.unmet == row.need and row.allocated <= row.need
            for g in row.legs:
                per_vehicle[g.vehicle] = per_vehicle.get(g.vehicle, 0) + g.quantity
        for vid, used in per_vehicle.items():
            assert used <= r.vehicles_eff[vid][1]
        assert a.used == sum(per_vehicle.values()) and a.used + a.capacity_left == r.capacity


def test_stock_is_blamed_only_when_every_open_depot_has_run_out(snap):
    """With 50% more demand Base_02 Fuel stays short while Depot_B still holds Fuel, so vehicles are the limit."""
    r = engine.compute(snap, Params(demand=0.5))
    a = allocate(r, snap)
    row = next(x for x in a.rows if (x.prio.item.location_id, x.prio.item.supply_id) == ("Base_02", "Fuel"))
    assert row.unmet and row.unmet_reason == "VEHICLE CAPACITY"
    for p in (Params(demand=0.5), Params(closed_depots=("Depot_A",)), Params(closed_depots=("Depot_B",), demand=0.5)):
        a = allocate(engine.compute(snap, p), snap)
        for x in a.rows:
            if x.unmet_reason == "DEPOT STOCK":
                assert all(a.depot_stock_after[(ev.depot_id, x.prio.item.supply_id)] < 1 for ev in x.routes)


def test_allocation_respects_depot_stock(snap):
    """Cut a depot's stock of one supply to a small amount; allocation must not ship more than that depot holds."""
    s = Snapshot(snap.locations, snap.supplies, snap.routes, snap.vehicles, snap.positions, dict(snap.depot_stock), snap.weather)
    for d in ("Depot_A", "Depot_B", "Depot_C"):
        s.depot_stock[(d, "Water")] = 100
    r = engine.compute(s, Params())
    a = allocate(r, s)
    shipped = {}
    for row in a.rows:
        for g in row.legs:
            if row.prio.item.supply_id == "Water":
                shipped[g.depot] = shipped.get(g.depot, 0) + g.quantity
    assert shipped and all(v <= 100 for v in shipped.values())
    water_rows = [x for x in a.rows if x.prio.item.supply_id == "Water"]
    assert any(x.unmet and x.unmet_reason == "DEPOT STOCK" for x in water_rows)
    assert all(a.depot_stock_after[k] >= 0 for k in a.depot_stock_after)


def test_allocation_with_no_vehicles_serves_nothing(snap):
    r = engine.compute(snap, Params())
    r.vehicles_eff = {k: (d, 0) for k, (d, _) in r.vehicles_eff.items()}
    a = allocate(r, snap)
    assert a.used == 0 and a.unmet == sum(x.need for x in a.rows)
    assert {x.unmet_reason for x in a.rows} == {"NO FEASIBLE ROUTE"}


def test_unserved_need_only_when_serving_depots_are_exhausted(snap):
    """Ranking is by priority, but a vehicle can only serve routes from its own depot, so a lower-ranked item on another
    depot may be served first. Whenever an item is left short for VEHICLE CAPACITY, every depot that can serve it must be out of capacity."""
    r = engine.compute(snap, Params(vehicles=0.5))
    a = allocate(r, snap)
    used = {}
    for row in a.rows:
        for g in row.legs:
            used[g.vehicle] = used.get(g.vehicle, 0) + g.quantity
    left_by_depot = {}
    for vid, (dep, cap) in r.vehicles_eff.items():
        left_by_depot[dep] = left_by_depot.get(dep, 0) + cap - used.get(vid, 0)
    assert [x.prio.score for x in a.rows] == sorted((x.prio.score for x in a.rows), reverse=True)  # plan is processed in priority order
    short = [x for x in a.rows if x.unmet and x.unmet_reason == "VEHICLE CAPACITY"]
    assert short
    for row in short:
        for d in {e.depot_id for e in r.routes_to(row.prio.item.location_id)}:
            assert left_by_depot.get(d, 0) == 0, f"{row.prio.item.location_id} left short while {d} still has capacity"


def _routes_per_vehicle(a):
    out = {}
    for row in a.rows:
        for g in row.legs:
            out.setdefault(g.vehicle, set()).add(g.route)
    return out


def test_every_critical_item_gets_its_minimum_in_the_seeded_scenario(snap):
    """Base_03 is reachable only from Depot_A, whose vehicles the top-ranked Water at Base_04 used to take completely."""
    a = allocate(engine.compute(snap, Params()), snap)
    crit = {(x.prio.item.location_id, x.prio.item.supply_id): x for x in a.rows if x.prio.item.status == "CRITICAL"}
    assert len(crit) == 8 and a.rows[0] is crit[("Base_04", "Water")]
    assert all(x.minimum > 0 and x.allocated >= x.minimum and x.legs for x in crit.values())
    assert {k[1] for k in crit if k[0] == "Base_03"} == {"Comms", "Engineering", "Shelter"}
    assert {g.depot for g in crit[("Base_04", "Water")].legs} == {"Depot_A", "Depot_B"}
    assert a.used == 33300


def test_a_higher_ranked_critical_item_cannot_starve_another(snap):
    """Only Depot_A has vehicles: the top-ranked need alone is larger than all of them, yet Base_03 is still served."""
    import dataclasses

    s = dataclasses.replace(snap, vehicles=[v for v in snap.vehicles if v.depot_id == "Depot_A"])
    r = engine.compute(s, Params())
    a = allocate(r, s)
    assert a.rows[0].prio.item.location_id == "Base_04" and a.rows[0].need > r.capacity
    assert all(x.legs and x.minimum_unmet == 0 for x in a.rows if x.prio.item.location_id == "Base_03" and x.prio.item.status == "CRITICAL")


def test_minimum_need_lifts_stock_to_lead_time_plus_three_days_and_never_exceeds_the_need():
    from app.services.inventory import minimum_qty

    assert minimum_qty(100, 1.2, 150, 900) == 300  # 100 x (1.2 + 3) - 150 = 270, in 50-unit loads
    assert minimum_qty(100, 1.2, 150, 250) == 250
    assert minimum_qty(10, 1.0, 500, 100) == 0  # floored at zero, never negative


@pytest.mark.parametrize("stock", [0.5, 100.5])
def test_allocation_handles_fractional_depot_stock_without_looping(snap, stock):
    """LOG-01: fractional depot stock below 1 unit previously caused an infinite loop after int() truncation."""
    s = Snapshot(snap.locations, snap.supplies, snap.routes, snap.vehicles, snap.positions, dict(snap.depot_stock), snap.weather)
    for d in ("Depot_A", "Depot_B", "Depot_C"):
        s.depot_stock[(d, "Water")] = stock
    r = engine.compute(s, Params())
    a = allocate(r, s)
    shipped = {}
    for row in a.rows:
        for g in row.legs:
            assert g.quantity > 0
            if row.prio.item.supply_id == "Water":
                shipped[g.depot] = shipped.get(g.depot, 0) + g.quantity
    assert all(v <= int(stock) for v in shipped.values())
    assert all(a.depot_stock_after[k] >= 0 for k in a.depot_stock_after)
    water_rows = [x for x in a.rows if x.prio.item.supply_id == "Water"]
    assert any(x.unmet and x.unmet_reason == "DEPOT STOCK" for x in water_rows)


@pytest.mark.parametrize("d", (0, 0.2, 0.5))
@pytest.mark.parametrize("w", (0, 0.6, 1))
@pytest.mark.parametrize("v", (1, 0.9, 0.75, 0.5))
def test_a_vehicle_serves_one_route_per_plan(snap, d, w, v):
    a = allocate(engine.compute(snap, Params(demand=d, weather=w, vehicles=v)), snap)
    assert all(len(routes) == 1 for routes in _routes_per_vehicle(a).values())
    assert all(len({g.vehicle for g in x.legs}) == len(x.legs) for x in a.rows)  # one leg per vehicle, also when both passes load it


def test_genuine_shortage_names_the_unmet_critical_items_and_the_reason(snap):
    """With one small vehicle left at Depot_A, the minimums of the critical items cannot all be carried."""
    import dataclasses
    from app.serializers import below_minimum

    r = engine.compute(snap, Params())
    s = dataclasses.replace(snap, vehicles=[dataclasses.replace(v, available=v.id == "V003", capacity=500) for v in snap.vehicles])
    a = allocate(engine.compute(s, Params()), s)
    short = below_minimum(a)
    assert a.used == 500 and len(short) == 8
    assert all(x["minimum_unmet"] == x["minimum_need"] - x["allocated"] > 0 and x["unmet_reason"] == "VEHICLE CAPACITY" for x in short)
    empty = dataclasses.replace(snap, depot_stock={k: 0 if k[1] == "Comms" else v for k, v in snap.depot_stock.items()})
    assert [(x["location"], x["supply"], x["unmet_reason"]) for x in below_minimum(allocate(r, empty))] == [("Base_03", "Comms", "DEPOT STOCK")]
    assert below_minimum(allocate(r, snap)) == []


# ---------------- simulation
def test_displayed_scenario_figures_do_not_add_different_supplies(snap):
    from app.routers.simulation import HIGHER_IS_BETTER, LABELS

    r = simulation.run(snap, Params(0.2, 0.6, 0.5, 0.5))
    mixed = {"expected_shortage_units", "transport_need", "capacity_deficit", "allocated_units", "unmet_after_allocation"}
    assert not mixed & set(LABELS) and HIGHER_IS_BETTER <= set(LABELS) and set(LABELS) <= set(r["after"])
    why = " ".join(r["explanation"])
    assert all(f"{r['after'][k]:,.0f}" not in why for k in mixed - {"allocated_units"})  # that one equals the fleet capacity here
    assert r["after"]["unmet_items"] > r["before"]["unmet_items"] and f"to {r['after']['unmet_items']} of {r['after']['needs']}" in why


def test_baseline_simulation_has_no_change(snap):
    out = simulation.run(snap, Params())
    assert out["before"] == out["after"]
    assert all(l["before"] == l["after"] for l in out["locations"])
    assert "No location changed status" in out["explanation"][-1]


def test_simulation_worsens_every_risk_metric_under_stress(snap):
    out = simulation.run(snap, Params(0.3, 1, 1, 0.6))
    b, a = out["before"], out["after"]
    assert a["critical_items"] > b["critical_items"] and a["transport_capacity"] < b["transport_capacity"]
    assert a["mean_route_risk"] > b["mean_route_risk"] and a["mean_eta_delay_h"] > b["mean_eta_delay_h"]
    assert a["capacity_deficit"] > b["capacity_deficit"] and a["unmet_after_allocation"] > b["unmet_after_allocation"]
    assert a["overall_risk_index"] > b["overall_risk_index"] and a["expected_shortage_units"] > b["expected_shortage_units"]
    text = " ".join(out["explanation"])
    for needle in ("Demand +30%", "Severe weather", "Poor road", "Fleet availability 60%", "loses the most time"):
        assert needle in text
    assert any(l["before"] != l["after"] for l in out["locations"])


@pytest.mark.parametrize(
    "p,metric,direction",
    [
        (Params(demand=0.5), "critical_items", 1),
        (Params(road=1), "mean_eta_delay_h", 1),
        (Params(weather=1), "mean_route_risk", 1),
        (Params(vehicles=0.5), "transport_capacity", -1),
    ],
)
def test_each_lever_moves_its_metric(snap, p, metric, direction):
    out = simulation.run(snap, p)
    delta = out["after"][metric] - out["before"][metric]
    assert delta * direction > 0


def test_simulation_is_deterministic(snap):
    assert simulation.run(snap, Params(0.2, 0.5, 0.5, 0.8)) == simulation.run(snap, Params(0.2, 0.5, 0.5, 0.8))


# ---------------- IoT
def test_iot_receive_issue_count():
    assert iot.apply_event(100, "RECEIVE", 50).after == 150
    assert iot.apply_event(100, "ISSUE", 30).after == 70
    assert iot.apply_event(100, "COUNT", 80).after == 80
    x = iot.apply_event(100, "ISSUE", 500)
    assert x.after == 0 and x.clipped and x.delta == -100


@pytest.mark.parametrize("t,q", [("BOGUS", 5), ("ISSUE", -1), ("RECEIVE", 0)])
def test_iot_rejects_bad_events(t, q):
    with pytest.raises(iot.IotError):
        iot.apply_event(100, t, q)


def test_iot_event_changes_inventory_risk(snap):
    """A RECEIVE scan on the critical Base_04 Medical item should lift it out of CRITICAL."""
    key = ("Base_04", "Medical")
    before = engine.compute(snap, Params())
    stock = next(p.stock for p in snap.positions if (p.location_id, p.supply_id) == key)
    from app.seed_data import snapshot_from_dataset, build_dataset

    new = snapshot_from_dataset(build_dataset(), {key: iot.apply_event(stock, "RECEIVE", 2000).after})
    after = engine.compute(new, Params())
    gi = lambda r: next(i for i in r.items if (i.location_id, i.supply_id) == key)
    assert gi(before).status == "CRITICAL" and gi(after).status == "NORMAL"
    assert after.n_critical == before.n_critical - 1


def test_iot_generator_is_deterministic_and_valid(snap):
    r = engine.compute(snap, Params())
    a = allocate(r, snap)
    e1, e2 = iot.generate_events(r, a, 10, 7), iot.generate_events(r, a, 10, 7)
    assert e1 == e2 and len(e1) == 10
    assert all(e["event_type"] in iot.EVENT_TYPES and e["quantity"] > 0 and e["device_id"].startswith("ESP32-SIM") for e in e1)
    assert all(c["simulated"] for c in iot.feed_from_allocation(a))


# ---------------- closed corridors and zero demand
def test_closed_corridor_is_never_offered_as_the_best_route(snap):
    """Severe weather closes the only corridor to Base_05: no screen may still name it as the best route."""
    from app.serializers import insight_dict, location_dict
    from app.services.explain import why_at_risk

    r = engine.compute(snap, Params(weather=1.0))
    loc = next(l for l in snap.forward if l.id == "Base_05")
    d = location_dict(loc, r, snap)
    assert d["best_route"] is None and d["best_route_risk"] is None
    why = why_at_risk(r, "Base_05")
    assert why["best_route"] is None and "no usable route" in why["summary"]
    item = next(i for i in r.items if i.location_id == "Base_05" and i.status != "NORMAL")
    assert "route closed" in insight_dict(item, r, allocate(r, snap))["reason"].lower()


def test_best_route_on_the_map_is_the_route_the_selection_picks(snap):
    from app.serializers import location_dict
    from app.services import routing as rt

    for p in (Params(), Params(demand=0.5), Params(vehicles=0.5), Params(weather=1.0), Params(road=1.0), Params(0.5, 1, 1, 0.5)):
        r = engine.compute(snap, p)
        for loc in snap.forward:
            rows = rt.rank_routes(r.routes, r.vehicles_eff, loc.id, sum(i.qty for i in r.items if i.location_id == loc.id))
            picked = next((x["ev"].id for x in rows if x["feasible"]), None)
            assert location_dict(loc, r, snap)["best_route"] == picked


def test_zero_forecast_demand_does_not_break_the_engine(snap):
    """R-02: zero-demand items have unbounded (None) cover, never 999, and never distort mean_days_cover."""
    import dataclasses
    import json as _json
    from app.serializers import alert_dict, insight_dict, item_dict, location_dict
    from app.services.explain import why_at_risk

    ps = snap.positions[0]
    idle = dataclasses.replace(snap, positions=[dataclasses.replace(ps, f7=0.0, fut=tuple([0.0] * 30)), *snap.positions[1:]])
    base_r = engine.compute(snap, Params())
    r = engine.compute(idle, Params())
    i = next(x for x in r.items if (x.location_id, x.supply_id) == (ps.location_id, ps.supply_id))
    assert i.days is None and i.stockout_date is None and i.short == 0
    # Mean cover excludes the unbounded item instead of jumping +20 days
    expected_finite = [x.days for x in base_r.items if (x.location_id, x.supply_id) != (ps.location_id, ps.supply_id)]
    assert r.avg_days == pytest.approx(sum(expected_finite) / len(expected_finite), abs=1e-9)
    assert r.unbounded_items == 1
    _json.dumps(item_dict(i), allow_nan=False)
    _json.dumps(alert_dict(i), allow_nan=False)
    _json.dumps(insight_dict(i, r, allocate(r, idle)), allow_nan=False)
    sim = simulation.run(idle, Params(demand=0.2))
    assert sim["before"]["unbounded_cover_items"] == 1
    assert sim["before"]["mean_days_cover"] == pytest.approx(r.avg_days, abs=0.02)
    # Zero-demand + zero-stock is still WARNING (below safety) with unbounded cover
    zs = dataclasses.replace(snap, positions=[dataclasses.replace(ps, stock=0.0, f7=0.0, fut=tuple([0.0] * 30)), *snap.positions[1:]])
    rz = engine.compute(zs, Params())
    iz = next(x for x in rz.items if (x.location_id, x.supply_id) == (ps.location_id, ps.supply_id))
    assert iz.days is None and iz.stockout_date is None and iz.status == "WARNING"
    _json.dumps(why_at_risk(rz, ps.location_id), allow_nan=False)
    # All-zero-demand location has min_days=None, min_supply=None
    loc_id = snap.forward[0].id
    all_zero = dataclasses.replace(
        snap,
        positions=[dataclasses.replace(p, f7=0.0, fut=tuple([0.0] * 30)) if p.location_id == loc_id else p for p in snap.positions],
    )
    raz = engine.compute(all_zero, Params())
    loc_d = location_dict(snap.forward[0], raz, all_zero)
    assert loc_d["min_days"] is None and loc_d["min_supply"] is None


def test_priority_and_lead_time_exclude_closed_corridors(snap):
    """R-01 & R-05: closed corridors are never exposed as best_route on priority or as achievable lead_days."""
    import dataclasses
    from app.serializers import item_dict
    from app.services.explain import why_at_risk
    from app.services.priority import prioritise

    rw = engine.compute(snap, Params(weather=1.0))
    b5_prio = [p for p in prioritise(rw) if p.item.location_id == "Base_05"]
    assert b5_prio and all(p.best_route is None and not p.route_feasible for p in b5_prio)
    b5_item = next(i for i in rw.items if i.location_id == "Base_05" and i.status != "NORMAL")
    d = item_dict(b5_item)
    assert d["route_feasible"] is False and d["lead_days"] is None and d["theoretical_lead_days"] > 1.0
    why = why_at_risk(rw, "Base_05")
    assert "no achievable replenishment lead time" in why["summary"]
    assert all(x["route_feasible"] is False and x["lead_days"] is None and x["theoretical_lead_days"] > 1.0 for x in why["items"])
    # No available vehicles at all also returns best_route=None
    nv = dataclasses.replace(snap, vehicles=[dataclasses.replace(v, available=False) for v in snap.vehicles])
    rnv = engine.compute(nv, Params())
    assert all(p.best_route is None and not p.route_feasible for p in prioritise(rnv))


def test_cover_beyond_the_planning_limit_is_unbounded(snap):
    """An item that is no longer used decays to a tiny forecast, not to zero: it must not crash the dates or distort the mean."""
    import dataclasses

    base = engine.compute(snap, Params())
    ps = snap.positions[0]
    others = [i.days for i in base.items if (i.location_id, i.supply_id) != (ps.location_id, ps.supply_id)]
    for f7 in (1e-12, 0.0005, ps.stock / 400):
        r = engine.compute(dataclasses.replace(snap, positions=[dataclasses.replace(ps, f7=f7), *snap.positions[1:]]), Params())
        i = r.items[0]
        assert i.days is None and i.stockout_date is None and r.unbounded_items == 1
        assert r.avg_days == pytest.approx(sum(others) / len(others))
    near = engine.compute(dataclasses.replace(snap, positions=[dataclasses.replace(ps, f7=ps.stock / 300), *snap.positions[1:]]), Params()).items[0]
    assert near.days == pytest.approx(300) and near.stockout_date is not None


def test_weather_scale_short_array_and_high_weather_guard(snap):
    import dataclasses

    short = dataclasses.replace(snap, weather=snap.weather[: snap.nd + 2])
    scale = engine.weather_scale(short, (100.0,) * 7, 1.0, 0.6, days=7)
    assert scale >= 1.0

    empty = dataclasses.replace(snap, weather=snap.weather[: snap.nd])
    assert engine.weather_scale(empty, (100.0,) * 7, 1.0, 0.6, days=7) == 1.0

    severe = dataclasses.replace(snap, weather=[0.95] * len(snap.weather))
    r_base = engine.compute(severe, Params(weather=0.0))
    r_worse = engine.compute(severe, Params(weather=0.8))
    assert r_worse.avg_route_risk >= r_base.avg_route_risk


def test_recommendation_does_not_claim_a_shortage_that_is_not_there(snap):
    import dataclasses
    from app.services.recommendation import recommend

    ps = dataclasses.replace(snap.positions[0], f7=0.0, stock=snap.positions[0].safety_stock * 0.5)
    changed = dataclasses.replace(snap, positions=[ps, *snap.positions[1:]])
    r = engine.compute(changed, Params())
    a = allocate(r, changed)
    assert r.items[0].status == "WARNING" and "exceeds" not in recommend(r, r.items[0], a.row_for(r.items[0]))["reason"]
    short = next(i for i in r.items if i.short > 0)
    assert "exceeds available inventory" in recommend(r, short, a.row_for(short))["reason"]


def test_recommendation_names_the_whole_elevation_band(snap):
    """ "Very high (>3,000 m)" was cut to its first word: "mountain terrain at very elevation"."""
    from app.services.recommendation import recommend

    r = engine.compute(snap, Params())
    a = allocate(r, snap)
    reasons = [recommend(r, i, a.row_for(i))["reason"] for i in r.items]
    assert any("terrain at very high elevation." in x for x in reasons)
    assert not any("at very elevation" in x for x in reasons)


def test_statistical_forecast_is_never_negative():
    """Demand that stops abruptly gives a falling trend; the database rejects negative forecasts and the refresh would fail."""
    from app.services import forecasting as F

    _, fut = F.fit_and_forecast([100.0] * 104 + [0.0] * 8, 0.0, [0.0] * 142)
    assert min(fut) == 0.0
