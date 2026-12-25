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
        "critical_items": res.n_critical, "warning_items": res.n_warning, "shortage_locations": res.shortage_locations,
        "expected_shortage_units": res.short_total, "transport_capacity": res.capacity, "capacity_deficit": res.deficit,
        "transport_need": res.need, "mean_route_risk": round(res.avg_route_risk * 100, 2),
        "mean_eta_delay_h": round(res.mean_delay, 3), "overall_risk_index": res.risk_index,
        "unmet_after_allocation": alloc.unmet, "allocated_units": alloc.used,
        "mean_days_cover": None if res.avg_days is None else round(res.avg_days, 2),
        "unbounded_cover_items": res.unbounded_items,
        "weather_index": round(res.weather, 3),
        "needs": len(alloc.rows), "unmet_items": sum(r.unmet > 0 for r in alloc.rows),
        "critical_below_minimum": sum(r.minimum_unmet > 0 for r in alloc.rows),
    }


def run(snap, p: Params, base_params: Params = Params()) -> dict:
    B = engine.compute(snap, base_params)
    A = engine.compute(snap, p)
    ab, aa = allocate(B, snap), allocate(A, snap)
    before, after = metrics(B, ab), metrics(A, aa)
    why = []
    if p.demand:
        if B.avg_days is not None and A.avg_days is not None:
            why.append(f"Demand +{round(p.demand * 100)}% scales every item's burn rate, cutting mean cover from {B.avg_days:.1f} d to {A.avg_days:.1f} d.")
        else:
            why.append(f"Demand +{round(p.demand * 100)}% scales every item with positive forecast demand.")
    if p.weather:
        why.append(f"{weather_label(p.weather)} weather lifts consumption of weather-sensitive supplies (Water, Fuel, Shelter) and slows convoys; "
                   f"mean route risk {B.avg_route_risk * 100:.0f} \u2192 {A.avg_route_risk * 100:.0f}.")
    if p.road:
        why.append(f"{road_scenario_label(p.road)} road condition cuts convoy speed, adding {A.mean_delay - B.mean_delay:.1f} h mean ETA and lengthening replenishment lead time.")
    if p.vehicles < 1:
        why.append(f"Fleet availability {round(p.vehicles * 100)}% reduces what the vehicles can carry from {fx(B.capacity)} to {fx(A.capacity)} scenario units.")
    if p.weather or p.road:
        k = max(((a, a.eta - b.eta) for a, b in zip(A.routes, B.routes, strict=True)), key=lambda x: x[1])
        why.append(f"Terrain amplifies these effects: {k[0].id} ({k[0].route.terrain_type}, terrain risk {round(k[0].terrain_risk * 100)}/100) slows most, +{k[1]:.1f} h ETA.")
    if after["unmet_items"] > before["unmet_items"]:
        reasons = sorted({r.unmet_reason for r in aa.rows if r.unmet})
        why.append(f"Needs the plan cannot cover in full rise from {before['unmet_items']} of {before['needs']} to {after['unmet_items']} of {after['needs']} (binding constraint: {', '.join(reasons).lower()}).")
    low = [r for r in aa.rows if r.minimum_unmet]
    if low:
        why.append("Critical items below their minimum need: " + "; ".join(f"{r.prio.item.supply_id} at {r.prio.item.location_id} ({fx(r.minimum_unmet)} of {fx(r.minimum)} scenario units missing, {r.unmet_reason.lower()})" for r in low) + ".")
    changed = [l.id for l, b in zip(A.locs, B.locs, strict=True) if l.status != b.status]
    why.append(f"Status escalated at: {', '.join(changed)}." if changed else "No location changed status; margins narrowed only.")
    return {
        "params": p.as_dict(), "before": before, "after": after,
        "locations": [{"id": b.id, "before": b.status, "after": a.status, "days_before": None if b.min_days is None else round(b.min_days, 2), "days_after": None if a.min_days is None else round(a.min_days, 2)} for b, a in zip(B.locs, A.locs, strict=True)],
        "routes": [{"id": b.id, "eta_before": round(b.eta, 2), "eta_after": round(a.eta, 2), "risk_before": round(b.risk * 100), "risk_after": round(a.risk * 100)} for b, a in zip(B.routes, A.routes, strict=True)],
        "explanation": why,
    }
