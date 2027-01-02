"""Deterministic, rule-based recommendation engine (no external AI model): puts one row of the dispatch plan into words."""

from __future__ import annotations

from . import routing as rt
from . import terrain as T
from .inventory import MAX_COVER_DAYS


def fx(v, d=0):
    return f"{v:,.{d}f}"


def recommend(result, item, row) -> dict:
    """What the dispatch plan does for one item and why. `row` is the item's AllocRow, or None when the plan has no need for it.
    Source, vehicle and route are those of the largest load."""
    none = {"source": None, "vehicle": None, "route": None}
    if not item.route_feasible:
        ranked = rt.rank_routes(result.routes, result.vehicles_eff, item.location_id, item.qty)
        return {**none, "reason": f"No route can serve this location ({rt.blocked_text(ranked)}); escalate transport allocation."}
    cover_desc = f"more than {MAX_COVER_DAYS} d" if item.days is None else f"{item.days:.1f} d"
    reason = (
        f"Predicted consumption ({fx(item.dem * 14)} scenario units / 14 d) {'exceeds' if item.short else 'is within'} available inventory ({fx(item.stock)}); "
        f"cover is {cover_desc} against a {item.lead:.1f} d replenishment lead time. "
    )
    if row is None:
        return {**none, "reason": reason + "The dispatch plan sends nothing because no resupply quantity is needed."}
    if not row.legs:
        return {
            **none,
            "reason": reason
            + f"The dispatch plan sends nothing of the {fx(row.need)} scenario units needed ({row.unmet_reason.lower()}); escalate transport allocation.",
        }
    main = max(row.legs, key=lambda g: g.quantity)
    best = result.route(main.route)
    loads = ", ".join(f"{g.vehicle} from {g.depot} on {g.route} ({fx(g.quantity)})" for g in row.legs)
    short = f"; {fx(row.unmet)} stay unmet ({row.unmet_reason.lower()})" if row.unmet else ""
    reason += (
        f"The dispatch plan sends {fx(row.allocated)} of {fx(row.need)} scenario units: {loads}{short}. "
        f"{best.id}: route risk {T.risk_level(best.risk)}, ETA {best.eta:.1f} h, {best.route.terrain_type} terrain at {best.route.elevation_label.split(' (')[0].lower()} elevation."
    )
    return {"source": main.depot, "vehicle": main.vehicle, "route": main.route, "reason": reason}
