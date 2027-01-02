from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse

from .. import repository as repo
from ..schemas import PriorityOut
from ..serializers import below_minimum, insight_dict, iso_date, item_dict, legs_dict, location_dict, route_dict, supply_plan, vehicle_use
from ..services import model_service as ms, report, simulation, snapshot_cache
from ..services import status as st
from ..services.allocation import allocate
from ..services.balance import uneven_stock
from ..services.domain import ND, NF, T0, Params, day_date
from ..services.explain import why_at_risk
from ..services.inventory import by_cover, risk_band
from ..services.priority import WEIGHTS, prioritise
from .common import Ctx

router = APIRouter(prefix="/api", tags=["decision-support"])


@router.get("/priority", response_model=list[PriorityOut])
def priority(limit: int = Query(0, ge=0, le=100), c: Ctx = Depends()):
    """Supply priority queue: decision-support priority score from shortage, deficit, criticality, lead time, route feasibility, capacity."""
    rows = prioritise(c.res)
    rows = rows[:limit] if limit else rows
    return [
        {
            "rank": k,
            "location": p.item.location_id,
            "supply": p.item.supply_id,
            "status": p.item.status,
            "score": p.score,
            "components": {k2: round(v, 3) for k2, v in p.components.items()},
            "days_cover": None if p.item.days is None else round(p.item.days, 2),
            "stockout_date": iso_date(p.item.stockout_date),
            "replenish_qty": p.item.qty,
            "best_route": p.best_route if p.route_feasible else None,
            "route_feasible": p.route_feasible,
        }
        for k, p in enumerate(rows, 1)
    ]


@router.get("/priority/weights")
def priority_weights():
    return {"weights": WEIGHTS, "note": "Fixed, documented assumptions; not calibrated against real operations."}


@router.get("/allocation")
def allocation(c: Ctx = Depends()):
    """Dispatch plan: minimum need of every critical item first, then top-up by priority; within depot stock, vehicle capacity and one route per vehicle."""
    a = allocate(c.res, c.snap)
    reasons: dict = {}
    for r in a.rows:
        if r.unmet:
            reasons[r.unmet_reason] = reasons.get(r.unmet_reason, 0) + r.unmet
    depot = [
        {
            "depot": d,
            "supply": s,
            "start": c.snap.depot_stock[(d, s)],
            "remaining": a.depot_stock_after[(d, s)],
            "used": c.snap.depot_stock[(d, s)] - a.depot_stock_after[(d, s)],
        }
        for (d, s) in c.snap.depot_stock
        if c.snap.depot_stock[(d, s)] != a.depot_stock_after[(d, s)]
    ]
    return {
        "label": "Decision-Support Allocation \u2014 Illustrative Scenario",
        "total_need": c.res.need,
        "fleet_capacity": c.res.capacity,
        "allocated": a.used,
        "unmet": a.unmet,
        "capacity_left": a.capacity_left,
        "pooled_fleet_deficit": c.res.deficit,
        "unmet_by_reason": reasons,
        "by_supply": supply_plan(a),
        "critical_below_minimum": below_minimum(a),
        "rows": [
            {
                "rank": k,
                "location": r.prio.item.location_id,
                "supply": r.prio.item.supply_id,
                "score": r.prio.score,
                "safety_deficit": r.safety_deficit,
                "lead_days": round(r.prio.item.lead, 2) if r.prio.item.route_feasible else None,
                "theoretical_lead_days": round(r.prio.item.lead, 2),
                "route_feasible": r.prio.item.route_feasible,
                "need": r.need,
                "allocated": r.allocated,
                "minimum_need": r.minimum,
                "minimum_unmet": r.minimum_unmet,
                "unmet": r.unmet,
                "status": r.status,
                "unmet_reason": r.unmet_reason,
                "legs": legs_dict(r),
            }
            for k, r in enumerate(a.rows, 1)
        ],
        "vehicle_use": vehicle_use(a, c.res),
        "uneven_stock": uneven_stock(c.res),
        "depot_stock_used": sorted(depot, key=lambda d: -d["used"]),
        "notes": [
            "Every critical item first gets its minimum need: the quantity that leaves 3 days of forecast use once it arrives. The rest is topped up in priority order.",
            "A vehicle serves one route per plan.",
            "Allocation never exceeds effective vehicle capacity or the serving depot's stock of that supply.",
            "A need can stay unmet while a vehicle has space left, because each vehicle serves one route from its own depot.",
        ],
    }


@router.get("/report", response_class=HTMLResponse)
def planning_report(c: Ctx = Depends()):
    """The planning report for the current scenario as one printable HTML file."""
    a, mf = allocate(c.res, c.snap), ms.resolve_forecast()
    html = report.build(
        c.res, a, simulation.run(c.snap, c.p), vehicle_use(a, c.res), uneven_stock(c.res), f"{mf.family.replace('_', ' ')} method ({mf.model_id})"
    )
    return HTMLResponse(html, headers={"Content-Disposition": 'attachment; filename="logistics-planning-report.html"'})


@router.get("/insights")
def insights(c: Ctx = Depends()):
    """AI Logistics Insight (deterministic rule-based engine), prioritised dispatch list and 'Why at risk' explanations."""
    alloc = allocate(c.res, c.snap)
    at_risk = sorted([i for i in c.res.items if i.status != "NORMAL"], key=by_cover)
    crit = [i for i in at_risk if i.status == "CRITICAL"]
    top = (crit or at_risk or [None])[0]
    return {
        "engine": "deterministic rule-based recommendation engine; no external AI model is used",
        "top": insight_dict(top, c.res, alloc) if top else None,
        "dispatch": [insight_dict(i, c.res, alloc) for i in at_risk[:5]],
        "why_at_risk": [w for w in (why_at_risk(c.res, l.id) for l in c.res.locs if l.status != "NORMAL") if w],
        "at_risk_count": len(at_risk),
    }


def _kpis_dict(snap, res) -> dict:
    crit = [i for i in res.items if i.status == "CRITICAL"]
    band, level = risk_band(res.risk_index)
    return {
        "locations": len(snap.locations),
        "depots": len(snap.depots),
        "forward": len(snap.forward),
        "critical_shortages": len(crit),
        "warning_locations": sum(1 for l in res.locs if l.status == "WARNING"),
        "critical_locations": sum(1 for l in res.locs if l.status == "CRITICAL"),
        "vehicles_available": sum(1 for _, (_d, cp) in res.vehicles_eff.items() if cp),
        "vehicles_total": len(snap.vehicles),
        "transport_capacity": res.capacity,
        "supplies_at_risk_units": res.short_total,
        "risk_index": res.risk_index,
        "risk_band": band,
        "risk_level": level,
        "transport_need": res.need,
        "capacity_deficit": res.deficit,
    }


@router.get("/dashboard")
def dashboard(c: Ctx = Depends()):
    """KPIs, aggregate forecast chart, system status, data coverage and data-pipeline summary."""
    res, snap, db = c.res, c.snap, c.db
    s = repo.forecast_series(db, None, None)
    chart = [{"date": day_date(d).date().isoformat(), "actual": s["actual"][d], "forecast": None} for d in range(ND - 30, ND)]
    chart[-1]["forecast"] = s["actual"][-1]
    chart += [{"date": day_date(ND + k).date().isoformat(), "actual": None, "forecast": sum(i.fut[k] * i.scale for i in res.items)} for k in range(14)]
    h = repo.health(db)
    n_rec = h["counts"]["consumption"]
    base_res = res if res.params.is_baseline else snapshot_cache.get_or_load(db, Params())[1]
    at_risk = [i for i in res.items if i.status != "NORMAL"]
    return {
        "kpis": _kpis_dict(snap, res),
        "forecast_chart": chart,
        "scenario": res.params.as_dict(),
        "scenario_active": not res.params.is_baseline,
        "system_status": st.engine_status(snap, res, base_res, n_rec, len(snap.positions)),
        "data_coverage": {
            "historical_days": ND,
            "forward_locations": len(snap.forward),
            "supply_types": len(snap.supplies),
            "historical_records": n_rec,
            "depots": len(snap.depots),
            "routes": len(snap.routes),
            "vehicles": len(snap.vehicles),
        },
        "pipeline": [
            {"stage": "Consumption", "detail": f"{n_rec:,} records"},
            {"stage": "Inventory", "detail": f"{len(res.items)} positions"},
            {"stage": "Weather", "detail": f"{ND + NF}-day index"},
            {"stage": "Transport", "detail": f"{len(snap.vehicles)} vehicles"},
            {"stage": "Routes", "detail": f"{len(snap.routes)} routes \u00b7 terrain"},
            {"stage": "Prediction Engine", "detail": f"{len(snap.positions)} forecasts \u00b7 {NF}-day outlook"},
            {"stage": "Risk Engine", "detail": f"{res.n_critical} critical \u00b7 {res.n_warning} warning items"},
            {"stage": "Recommendation Engine", "detail": f"{len(at_risk)} prioritised actions \u00b7 route selection"},
        ],
    }


@router.get("/dashboard/summary")
def dashboard_summary(limit: int = Query(7, ge=1, le=20), c: Ctx = Depends()):
    """Consolidated dashboard payload from a single cached snapshot: decisions, map overlay, risk matrix, transport, recent events and freshness."""
    res, snap, db = c.res, c.snap, c.db
    alloc = allocate(res, snap)
    lens = repo.route_geo_lengths(db)
    routes_list = [route_dict(e, res, lens.get(e.id)) for e in res.routes]
    routes_by_id = {r["id"]: r for r in routes_list}

    decisions = []
    for k, p in enumerate(prioritise(res)[:limit], 1):
        arow = alloc.row_for(p.item)
        legs = legs_dict(arow)
        route_id = legs[0]["route"] if legs else p.best_route if p.route_feasible else None  # never propose a closed corridor
        rinfo = routes_by_id.get(route_id) if route_id else None
        ins = insight_dict(p.item, res, alloc)
        decisions.append(
            {
                "rank": k,
                "location": p.item.location_id,
                "supply": p.item.supply_id,
                "status": p.item.status,
                "score": p.score,
                "days_cover": None if p.item.days is None else round(p.item.days, 2),
                "stockout_date": iso_date(p.item.stockout_date),
                "need": arow.need if arow else p.item.qty,
                "allocated": arow.allocated if arow else 0,
                "unmet": arow.unmet if arow else p.item.qty,
                "unmet_reason": arow.unmet_reason if arow else "",
                "minimum_need": arow.minimum if arow else 0,
                "minimum_unmet": arow.minimum_unmet if arow else 0,
                "legs": legs,
                "depot": (legs[0]["depot"] if legs else (rinfo["depot"] if rinfo else ins["source"])),
                "route_id": route_id,
                "eta_h": rinfo["eta_h"] if rinfo else None,
                "route_risk": rinfo["risk"] if rinfo else None,
                "route_risk_level": rinfo["risk_level"] if rinfo else None,
                "headline": ins["headline"],
                "reason": ins["reason"],
                "components": {ck: round(cv, 3) for ck, cv in p.components.items()},
            }
        )

    use = {u["vehicle"]: u for u in vehicle_use(alloc, res)}
    mf = ms.resolve_forecast()
    fmeta = repo.forecast_meta(db)
    return {
        "kpis": _kpis_dict(snap, res),
        "scenario": res.params.as_dict(),
        "scenario_active": not res.params.is_baseline,
        "freshness": {**repo.data_freshness(db), "models": fmeta["models"], "scenario_now": T0.isoformat()},
        "model": {"id": mf.model_id, "family": mf.family, "fallback_reason": mf.reason},
        "decisions": decisions,
        "locations": [location_dict(l, res, snap) for l in snap.locations],
        "routes": routes_list,
        "inventory_matrix": [item_dict(i) for i in res.items],
        "vehicles": [
            {
                "id": v.id,
                "depot_id": v.depot_id,
                "vehicle_type": v.vehicle_type,
                "capacity": v.capacity,
                "effective_capacity": res.vehicles_eff[v.id][1],
                "available": v.available,
                **{k: use[v.id][k] for k in ("route", "loaded", "used_pct")},
            }
            for v in snap.vehicles
        ],
        "transport": {
            "available_units": res.capacity,
            "committed_units": alloc.used,
            "short_units": res.deficit,
            "total_need_units": res.need,
            "unmet_units": alloc.unmet,
            "capacity_left_units": alloc.capacity_left,
            "by_supply": supply_plan(alloc),
            "critical_below_minimum": below_minimum(alloc),
        },
        "recent_events": repo.list_iot_events(db, 10),
    }
