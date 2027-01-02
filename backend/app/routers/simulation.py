from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from .. import auth, repository as repo
from ..database import get_db
from ..schemas import ScenarioIn
from ..services import simulation as sim, snapshot_cache
from ..services.domain import Params
from .common import check_ids, id_tuple, scenario

router = APIRouter(prefix="/api/simulation", tags=["what-if-simulation"])


@router.post("/run")
def run(body: ScenarioIn, request: Request, p: auth.Principal = Depends(auth.operator), db: Session = Depends(get_db)):
    """Recalculate shortage locations, inventory risk, ETA, route risk, transport capacity, allocation and recommendations
    for a scenario; returns before/after metrics and explanations. The run is stored in simulation_runs."""
    snap = snapshot_cache.get_snapshot(db)
    prm = Params(
        body.demand_increase,
        body.weather_severity,
        body.road_degradation,
        body.vehicle_availability,
        id_tuple(body.closed_routes),
        id_tuple(body.closed_depots),
        body.delay_days,
    )
    check_ids(snap, prm)
    out = sim.run(snap, prm)
    # Only `simulation_runs` is written, which the cached Snapshot never reads, so the cache stays warm.
    out["run_id"] = repo.save_simulation(db, out)
    auth.audit(p.username, "simulation_run", "success", target=str(out["run_id"]), ip=auth.get_client_ip(request), detail=prm.as_dict())
    return out


@router.get("/preview")
def preview(prm: Params = Depends(scenario), db: Session = Depends(get_db)):
    """The same calculation as /run for anyone, without storing anything (`run_id` is null)."""
    snap = snapshot_cache.get_snapshot(db)
    check_ids(snap, prm)
    return {**sim.run(snap, prm), "run_id": None}


@router.get("/runs")
def runs(limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)):
    return repo.list_simulations(db, limit)


HIGHER_IS_BETTER = {"mean_days_cover", "transport_capacity"}
# Only figures that do not add quantities of different supplies together.
LABELS = {
    "critical_items": "Critical items",
    "warning_items": "Warning items",
    "shortage_locations": "Locations at shortage risk",
    "overall_risk_index": "Overall risk index",
    "mean_days_cover": "Mean days of supply",
    "transport_capacity": "Fleet capacity (scenario units)",
    "unmet_items": "Needs not fully covered",
    "critical_below_minimum": "Critical items below minimum",
    "smaller_deliveries": "Deliveries smaller than in the baseline plan",
    "out_before_delivery": "Needs that run out before a delivery arrives",
    "unreachable_needs": "Needs that no route can reach",
    "mean_route_risk": "Mean route risk",
    "mean_eta_delay_h": "Mean ETA delay (h)",
    "weather_index": "Weather index",
}


@router.get("/compare")
def compare(a: int = Query(..., ge=1), b: int = Query(..., ge=1), db: Session = Depends(get_db)):
    """Side-by-side comparison of two saved scenario runs, computed from the stored 'after' metrics (nothing is re-simulated).
    `same_baseline` is false when the inventory/forecast state differed between the two runs (e.g. events were recorded in between), in which case
    differences mix scenario effects and baseline changes and the response says so."""
    rows = repo.get_simulations_by_ids(db, [a, b])
    if a not in rows or b not in rows:
        raise HTTPException(404, "unknown simulation run")
    ra, rb = rows[a], rows[b]
    metrics = []
    for k in LABELS:
        if k in ra["after"] and k in rb["after"]:
            va, vb = ra["after"][k], rb["after"][k]
            if va is None or vb is None:
                d, pct, better = None, None, "same"
            else:
                d = round(vb - va, 3)
                pct = None if va == 0 else round(100 * d / abs(va), 1)
                better = "same" if d == 0 else (("b" if d > 0 else "a") if k in HIGHER_IS_BETTER else ("a" if d > 0 else "b"))
            metrics.append(
                {"metric": k, "label": LABELS[k], "a": va, "b": vb, "delta": d, "delta_pct": pct, "better": better if k != "weather_index" else "same"}
            )
    same = ra["before"] == rb["before"]
    return {
        "a": {"id": a, "created_at": ra["created_at"], "params": ra["params"]},
        "b": {"id": b, "created_at": rb["created_at"], "params": rb["params"]},
        "same_baseline": same,
        "metrics": metrics,
        "note": "Both runs start from the same baseline state; differences are caused by the scenario settings. Critical items and the risk index measure days of stock and routes; they do not show how much is delivered."
        if same
        else "WARNING: the baseline state differed between the two runs (stock, events or the planning rules changed in between), so differences mix scenario effects and baseline changes.",
    }
