"""What-If simulation: baseline vs scenario with before/after metrics and explanations."""

from __future__ import annotations

from . import engine
from .allocation import allocate
from .domain import Params
from .explain import road_scenario_label, weather_label
from .recommendation import fx


def metrics(res, alloc) -> dict:
    """The *_units, transport_* and capacity_deficit figures add different supplies together: kept for stored runs and older clients, not for display."""
    return {
        "critical_items": res.n_critical,
        "warning_items": res.n_warning,
        "shortage_locations": res.shortage_locations,
        "expected_shortage_units": res.short_total,
        "transport_capacity": res.capacity,
        "capacity_deficit": res.deficit,
        "transport_need": res.need,
        "mean_route_risk": round(res.avg_route_risk * 100, 2),
        "mean_eta_delay_h": round(res.mean_delay, 3),
        "overall_risk_index": res.risk_index,
        "unmet_after_allocation": alloc.unmet,
        "allocated_units": alloc.used,
        "mean_days_cover": None if res.avg_days is None else round(res.avg_days, 2),
        "unbounded_cover_items": res.unbounded_items,
        "weather_index": round(res.weather, 3),
        "needs": len(alloc.rows),
        "unmet_items": sum(r.unmet > 0 for r in alloc.rows),
        "critical_below_minimum": sum(r.minimum_unmet > 0 for r in alloc.rows),
        "out_before_delivery": len(out_before_delivery(alloc)),
        "unreachable_needs": sum(not r.prio.item.route_feasible for r in alloc.rows),
    }


def out_before_delivery(alloc) -> list:
    """Needs with bounded cover (<=365 d) whose stock is used up before a delivery that leaves now can arrive, or whose base no route reaches."""
    return [r for r in alloc.rows if r.prio.item.days is not None and (r.prio.item.days < r.prio.item.lead or not r.prio.item.route_feasible)]


def smaller_deliveries(before, after) -> list:
    """Needs that stay short and get less than in the baseline plan. Counts of needs hide these losses."""
    was = {(r.prio.item.location_id, r.prio.item.supply_id): r.allocated for r in before.rows}
    return [
        {"location": r.prio.item.location_id, "supply": r.prio.item.supply_id, "before": b, "after": r.allocated}
        for r in after.rows
        if r.unmet and r.allocated < (b := was.get((r.prio.item.location_id, r.prio.item.supply_id), 0))
    ]


def run(snap, p: Params, base_params: Params = Params()) -> dict:
    B = engine.compute(snap, base_params)
    A = engine.compute(snap, p)
    ab, aa = allocate(B, snap), allocate(A, snap)
    before, after = metrics(B, ab), metrics(A, aa)
    losses = smaller_deliveries(ab, aa)
    before["smaller_deliveries"], after["smaller_deliveries"] = 0, len(losses)
    why = []
    if p.demand:
        if B.avg_days is not None and A.avg_days is not None:
            why.append(f"Demand +{round(p.demand * 100)}% scales every item's burn rate, cutting mean cover from {B.avg_days:.1f} d to {A.avg_days:.1f} d.")
        else:
            why.append(f"Demand +{round(p.demand * 100)}% scales every item with positive forecast demand.")
    if p.weather:
        why.append(
            f"{weather_label(p.weather)} weather lifts consumption of weather-sensitive supplies (Water, Fuel, Shelter) and slows convoys; "
            f"mean route risk {B.avg_route_risk * 100:.0f} \u2192 {A.avg_route_risk * 100:.0f}."
        )
    weather_closed = [
        a.id
        for a, b in zip(A.routes, B.routes, strict=True)
        if a.closed_reason and not b.closed_reason and a.id not in p.closed_routes and a.depot_id not in p.closed_depots
    ]
    if weather_closed:
        why.append(f"Closed by the weather: {', '.join(weather_closed)}.")
    if p.road:
        why.append(
            f"{road_scenario_label(p.road)} road condition cuts convoy speed, adding {A.mean_delay - B.mean_delay:.1f} h mean ETA and lengthening replenishment lead time."
        )
    if p.vehicles < 1:
        why.append(
            f"Fleet availability {round(p.vehicles * 100)}% reduces what every available vehicle can carry"
            + ("." if p.closed_depots else f", in total from {fx(B.capacity)} to {fx(A.capacity)} scenario units.")
        )
    if p.closed_depots:
        poss = "their" if len(p.closed_depots) > 1 else "its"
        falls = "Together with the lower fleet availability, fleet capacity falls" if p.vehicles < 1 else "Fleet capacity falls"
        why.append(
            f"{', '.join(p.closed_depots)} out of use: {poss} stock and vehicles are unavailable, so {len([r for r in A.routes if r.depot_id in p.closed_depots])} routes are lost. {falls} from {fx(B.capacity)} to {fx(A.capacity)} scenario units."
        )
    if p.closed_routes:
        why.append(f"Closed by the scenario: {', '.join(p.closed_routes)}.")
    if p.delay_days:
        why.append(
            f"A supply delay of {p.delay_days:g} d lengthens every replenishment lead time, so an item needs {p.delay_days:g} d more cover to count as safe."
        )
    if (p.closed_routes or p.closed_depots) and after["unmet_items"] < before["unmet_items"]:
        why.append(
            f"Vehicles that can no longer use the closed route serve other bases instead, so fewer needs stay short in total ({before['unmet_items']} to {after['unmet_items']}), at the cost of the smaller deliveries listed here."
        )
    if losses:
        why.append(
            "Smaller deliveries than in the baseline plan: "
            + "; ".join(f"{x['supply']} to {x['location']} ({fx(x['before'])} to {fx(x['after'])} scenario units)" for x in losses)
            + "."
        )
    cut = [l.id for l, b in zip(A.locs, B.locs, strict=True) if b.route_feasible and not l.route_feasible]
    lost = {r.id for r in A.routes if r.id in p.closed_routes or r.depot_id in p.closed_depots}
    legs = lambda plan: {(r.prio.item.location_id, g.route) for r in plan.rows for g in r.legs}
    used, left = {b for b, route in legs(ab) if route in lost}, legs(aa)
    rerouted = [f"{b} by {' and '.join(sorted(route for x, route in left if x == b))}" for b in sorted(used & {b for b, _ in left})]
    if rerouted:
        why.append(f"Supplies now travel to {', '.join(rerouted)} only.")
    if cut:
        why.append(f"No usable route is left to {', '.join(cut)}: nothing can be delivered there until one reopens.")
    if p.weather or p.road:
        k = max(((a, a.eta - b.eta) for a, b in zip(A.routes, B.routes, strict=True) if not a.closed_reason), key=lambda x: x[1], default=None)
        if k:
            why.append(f"{k[0].id} loses the most time, +{k[1]:.1f} h ETA ({k[0].route.distance_km:g} km, {k[0].route.terrain_type.lower()} terrain).")
    if after["unmet_items"] > before["unmet_items"]:
        reasons = sorted({r.unmet_reason for r in aa.rows if r.unmet})
        why.append(
            f"Needs the plan cannot cover in full rise from {before['unmet_items']} of {before['needs']} to {after['unmet_items']} of {after['needs']} (binding constraint: {', '.join(reasons).lower()})."
        )
    dry = out_before_delivery(aa)
    if len(dry) > before["out_before_delivery"]:
        why.append(
            f"{len(dry)} needs run out before a delivery can arrive (baseline: {before['out_before_delivery']}): "
            + "; ".join(
                f"{r.prio.item.supply_id} at {r.prio.item.location_id} ({r.prio.item.days:.1f} d of stock, {f'{r.prio.item.lead:.1f} d to resupply' if r.prio.item.route_feasible else 'no usable route'})"
                for r in dry
            )
            + "."
        )
    low = [r for r in aa.rows if r.minimum_unmet]
    if low:
        why.append(
            "Critical items below their minimum need: "
            + "; ".join(
                f"{r.prio.item.supply_id} at {r.prio.item.location_id} ({fx(r.minimum_unmet)} of {fx(r.minimum)} scenario units missing, {r.unmet_reason.lower()})"
                for r in low
            )
            + "."
        )
    changed = [l.id for l, b in zip(A.locs, B.locs, strict=True) if l.status != b.status]
    why.append(
        f"Status escalated at: {', '.join(changed)}."
        if changed
        else "No location changed status. Status compares the stock left with the resupply time and the safety stock. It does not show whether a base can be reached."
    )
    return {
        "params": p.as_dict(),
        "before": before,
        "after": after,
        "locations": [
            {
                "id": b.id,
                "before": b.status,
                "after": a.status,
                "days_before": None if b.min_days is None else round(b.min_days, 2),
                "days_after": None if a.min_days is None else round(a.min_days, 2),
            }
            for b, a in zip(B.locs, A.locs, strict=True)
        ],
        "routes": [
            {
                "id": b.id,
                "eta_before": round(b.eta, 2),
                "eta_after": round(a.eta, 2),
                "risk_before": round(b.risk * 100),
                "risk_after": round(a.risk * 100),
                "blocked_reason": a.closed_reason,
            }
            for b, a in zip(B.routes, A.routes, strict=True)
        ],
        "smaller_deliveries": losses,
        "explanation": why,
    }
