"""Deterministic, rule-based recommendation engine (no external AI model)."""
from __future__ import annotations

from . import routing as rt
from . import terrain as T
from .inventory import MAX_COVER_DAYS


def fx(v, d=0):
    return f"{v:,.{d}f}"


def recommend(result, item) -> dict:
    """Best available depot / vehicle / route for one at-risk item (stand-alone, assumes full fleet availability)."""
    ranked = rt.rank_routes(result.routes, result.vehicles_eff, item.location_id, item.qty)
    rows = [r for r in ranked if r["feasible"]]
    if not rows:
        return {"source": None, "vehicle": None, "route": None,
                "reason": f"No route can serve this location ({rt.blocked_text(ranked)}); escalate transport allocation."}
    best = rows[0]["ev"]
    vs = [(vid, c) for vid, (d, c) in result.vehicles_eff.items() if d == best.depot_id and c > 0]
    suff = sorted([v for v in vs if v[1] >= item.qty], key=lambda v: v[1])
    veh = suff[0] if suff else max(vs, key=lambda v: v[1])
    elev = best.route.elevation_label.split(" ")[0].lower()
    cover_desc = f"more than {MAX_COVER_DAYS} d" if item.days is None else f"{item.days:.1f} d"
    reason = (f"Predicted consumption ({fx(item.dem * 14)} scenario units / 14 d) {'exceeds' if item.short else 'is within'} available inventory ({fx(item.stock)}); "
              f"cover is {cover_desc} against a {item.lead:.1f} d replenishment lead time. "
              f"{best.depot_id} has {veh[0]} ({fx(veh[1])} scenario units) available on {best.id} "
              f"(route risk {T.risk_level(best.risk)}, ETA {best.eta:.1f} h, {best.route.terrain_type} terrain at {elev} elevation)")
    reason += "; quantity exceeds one sortie, so split the dispatch." if veh[1] < item.qty else "."
    return {"source": best.depot_id, "vehicle": veh[0], "route": best.id, "reason": reason}
