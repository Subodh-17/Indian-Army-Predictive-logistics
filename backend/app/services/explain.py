"""Explainable risk ('Why at risk') and what-if explanations."""

from __future__ import annotations

from . import routing as rt
from . import terrain as T
from .inventory import MAX_COVER_DAYS, by_cover
from .recommendation import fx


def weather_label(v: float) -> str:
    return "Normal" if v == 0 else "Elevated" if v < 0.5 else "Heavy" if v < 1 else "Severe"


def road_scenario_label(v: float) -> str:
    return "Good" if v == 0 else "Fair" if v < 0.5 else "Poor"


def best_route(result, loc_id):
    """The route the route selection picks for everything this location needs, or None when no route is open."""
    need = sum(i.qty for i in result.items if i.location_id == loc_id)
    rows = rt.rank_routes(result.routes, result.vehicles_eff, loc_id, need)
    return rows[0]["ev"] if rows and rows[0]["feasible"] else None


def demand_change_pct(item) -> float:
    return (item.dem / item.hist7 - 1) * 100 if item.hist7 else 0.0


def why_at_risk(result, loc_id) -> dict | None:
    loc = next(l for l in result.locs if l.id == loc_id)
    items = sorted(
        [i for i in result.items if i.location_id == loc_id and i.status != "NORMAL"],
        key=by_cover,
    )[:3]
    if not items:
        return None
    br = best_route(result, loc_id)
    t = items[0]
    ch = demand_change_pct(t)
    cover_txt = f"more than {MAX_COVER_DAYS} days of cover" if t.days is None else f"{t.days:.1f} days of cover"
    lead_txt = (
        f"a {t.lead:.1f} day replenishment lead time"
        if t.route_feasible and br is not None
        else f"no achievable replenishment lead time (slowest closed or unserved corridor: {t.lead:.1f} d)"
    )
    route_txt = f"route risk {T.risk_level(br.risk)}" if br else "no usable route"
    return {
        "location": loc_id,
        "status": loc.status,
        "weather_index": round(result.weather, 2),
        "best_route": br.id if br else None,
        "best_route_risk_level": T.risk_level(br.risk) if br else None,
        "best_route_risk": round(br.risk * 100) if br else None,
        "items": [
            {
                "supply": i.supply_id,
                "demand_change_pct": round(demand_change_pct(i), 1),
                "stock": round(i.stock),
                "days_cover": None if i.days is None else round(i.days, 1),
                "safety": round(i.safety),
                "below_safety": i.stock < i.safety,
                "lead_days": round(i.lead, 1) if i.route_feasible else None,
                "theoretical_lead_days": round(i.lead, 1),
                "route_feasible": i.route_feasible,
            }
            for i in items
        ],
        "summary": (
            f"{t.supply_id}: forecast demand is {'+' if ch >= 0 else ''}{ch:.0f}% vs the last 7 days; {fx(t.stock)} scenario units "
            f"on hand is {'below' if t.stock < t.safety else 'above'} the {fx(t.safety)} safety stock, giving {cover_txt} "
            f"against {lead_txt}, with {route_txt} "
            f"at weather index {result.weather:.2f}."
        ),
    }
