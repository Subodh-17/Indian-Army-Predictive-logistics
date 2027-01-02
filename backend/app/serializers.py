"""Convert engine results to JSON-ready dicts."""

from __future__ import annotations

from .services import routing as rt, terrain as T
from .services.domain import ND, T0, day_date
from .services.explain import best_route
from .services.inventory import MAX_COVER_DAYS, status_basis
from .services.recommendation import recommend


def iso_date(dt) -> str | None:
    return None if dt is None else dt.date().isoformat()


def _cover(days, nd: int = 2) -> float | None:
    return None if days is None else round(days, nd)


def _date_in(days) -> str | None:
    return None if days is None else iso_date(day_date(ND + days))


def item_dict(i) -> dict:
    return {
        "location": i.location_id,
        "supply": i.supply_id,
        "stock": round(i.stock, 1),
        "safety_stock": round(i.safety, 1),
        "daily_use": round(i.dem, 2),
        "days_left": _cover(i.days, 2),
        "shortage_14d": i.short,
        "status": i.status,
        "lead_days": round(i.lead, 2) if i.route_feasible else None,
        "theoretical_lead_days": round(i.lead, 2),
        "route_feasible": i.route_feasible,
        "stockout_date": iso_date(i.stockout_date),
        "replenish_qty": i.qty,
        "days_earliest": _cover(i.earliest),
        "days_latest": _cover(i.latest),
        "stockout_earliest": _date_in(i.earliest),
        "stockout_latest": _date_in(i.latest),
        "status_basis": status_basis(i.status, i.days, i.lead),
        "below_safety": i.stock < i.safety,
    }


def alert_dict(i) -> dict:
    cover_txt = f"no stock-out within {MAX_COVER_DAYS} d" if i.days is None else f"{i.days:.1f} d cover \u00b7 stock-out {i.stockout_date:%d %b %Y}"
    lead_txt = f"lead {i.lead:.1f} d" if i.route_feasible else f"no usable route (theoretical {i.lead:.1f} d)"
    return {
        "location": i.location_id,
        "supply": i.supply_id,
        "severity": i.status,
        "days_cover": _cover(i.days, 1),
        "stockout_date": iso_date(i.stockout_date),
        "lead_days": round(i.lead, 1) if i.route_feasible else None,
        "theoretical_lead_days": round(i.lead, 1),
        "route_feasible": i.route_feasible,
        "message": f"{i.location_id} \u00b7 {i.supply_id}: {cover_txt} \u00b7 {lead_txt}",
    }


def route_dict(ev, res, geo_len=None) -> dict:
    cap = sum(c for d, c in res.vehicles_eff.values() if d == ev.depot_id)
    r, blocked = ev.route, rt.blocked_reason(ev, cap)
    return {
        "id": r.id,
        "depot": r.depot_id,
        "destination": r.dest_id,
        "distance_km": r.distance_km,
        "geo_length_km": geo_len,
        "road_condition": round(ev.road, 3),
        "road_label": T.road_label(ev.road),
        "terrain": {
            "type": r.terrain_type,
            "difficulty": r.terrain_difficulty,
            "elevation_band": r.elevation_band,
            "elevation_label": r.elevation_label,
            "risk": round(ev.terrain_risk, 4),
            "elevation_range_m": list(r.elevation_range_m) or None,
        },
        "nominal_speed_kmh": r.nominal_speed,
        "effective_speed_kmh": round(ev.speed, 2),
        "eta_h": round(ev.eta, 2),
        "delay_h": round(ev.delay, 2),
        "weather_risk": round(ev.weather_risk, 3),
        "weather_level": T.risk_level(ev.weather_risk),
        "risk": round(ev.risk, 4),
        "risk_level": T.risk_level(ev.risk),
        "vehicle_capacity": cap,
        "feasible": not blocked,
        "blocked_reason": blocked,
        "coordinates": [[a, b] for a, b in r.coords],
    }


def legs_dict(row) -> list:
    return [{"vehicle": g.vehicle, "route": g.route, "depot": g.depot, "quantity": g.quantity} for g in (row.legs if row else [])]


def insight_dict(i, res, alloc) -> dict:
    """Advice for one item, always the same vehicles, routes and quantities as the dispatch plan `alloc`."""
    row = alloc.row_for(i)
    rec = recommend(res, i, row)
    headline = (
        f"{i.location_id} is not projected to run out of {i.supply_id} within {MAX_COVER_DAYS} days."
        if i.days is None
        else f"{i.location_id} is projected to run out of {i.supply_id} in {i.days:.1f} days."
    )
    return {
        "location": i.location_id,
        "supply": i.supply_id,
        "days_cover": _cover(i.days, 1),
        "status": i.status,
        "headline": headline,
        "predicted_demand_14d": round(i.dem * 14),
        "stock": round(i.stock),
        "safety_stock": round(i.safety),
        "stockout_date": iso_date(i.stockout_date),
        "lead_days": round(i.lead, 1) if i.route_feasible else None,
        "theoretical_lead_days": round(i.lead, 1),
        "route_feasible": i.route_feasible,
        "replenish_qty": i.qty,
        "allocated": row.allocated if row else 0,
        "unmet": row.unmet if row else 0,
        "legs": legs_dict(row),
        "source": rec["source"],
        "vehicle": rec["vehicle"],
        "route": rec["route"],
        "reason": rec["reason"],
    }


def location_dict(loc, res, snap) -> dict:
    base = {"id": loc.id, "name": loc.name, "kind": loc.kind, "lat": loc.lat, "lon": loc.lon, "status": None}
    if loc.kind == "DEPOT":
        base["available_capacity"] = sum(c for d, c in res.vehicles_eff.values() if d == loc.id)
        return base
    ls = next(l for l in res.locs if l.id == loc.id)
    br = best_route(res, loc.id)
    base.update(
        {
            "status": ls.status,
            "n_critical": ls.n_critical,
            "n_warning": ls.n_warning,
            "n_normal": ls.n_normal,
            "min_days": _cover(ls.min_days, 2),
            "min_supply": ls.min_supply,
            "short_units": ls.short,
            "demand_per_day": round(ls.dem, 1),
            "best_route": br.id if br else None,
            "best_route_risk": round(br.risk, 3) if br else None,
        }
    )
    return base


def supply_plan(alloc) -> list:
    """Need and planned quantity per supply: quantities of different supplies are never added together."""
    out: dict = {}
    for r in alloc.rows:
        s = out.setdefault(
            r.prio.item.supply_id, {"supply": r.prio.item.supply_id, "need": 0, "allocated": 0, "unmet": 0, "items": 0, "items_full": 0, "items_partial": 0}
        )
        s["need"] += r.need
        s["allocated"] += r.allocated
        s["unmet"] += r.unmet
        s["items"] += 1
        s["items_full"] += r.unmet == 0
        s["items_partial"] += r.status == "PARTIAL"
    return sorted(out.values(), key=lambda s: s["supply"])


def vehicle_use(alloc, res) -> list:
    """How full each vehicle leaves in this plan. used_pct is None for a vehicle that cannot be used."""
    legs = [g for r in alloc.rows for g in r.legs]
    out = []
    for vid, (depot, cap) in res.vehicles_eff.items():
        mine = [g for g in legs if g.vehicle == vid]
        loaded = sum(g.quantity for g in mine)
        out.append(
            {
                "vehicle": vid,
                "depot": depot,
                "route": mine[0].route if mine else None,
                "capacity": cap,
                "loaded": loaded,
                "used_pct": round(100 * loaded / cap) if cap else None,
            }
        )
    return out


def below_minimum(alloc) -> list:
    """Critical items the plan cannot bring to their minimum need, with the reason."""
    return [
        {
            "location": r.prio.item.location_id,
            "supply": r.prio.item.supply_id,
            "minimum_need": r.minimum,
            "allocated": r.allocated,
            "minimum_unmet": r.minimum_unmet,
            "unmet_reason": r.unmet_reason,
        }
        for r in alloc.rows
        if r.minimum_unmet
    ]


def sim_iso(minutes_before: int) -> str:
    from datetime import timedelta

    return (T0 - timedelta(minutes=minutes_before)).isoformat()
