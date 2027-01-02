from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from .. import auth, repository as repo
from ..database import get_db
from ..schemas import InventoryOut, StockEntryIn, StockOut
from ..serializers import alert_dict, item_dict
from ..services import inventory as inv_svc, model_service as ms
from .common import Ctx, IdQuery, OptIdQuery
from .iot import ingest

router = APIRouter(prefix="/api", tags=["inventory"])
ENTRY_NOTICE = "Exercise scenario: this changes the exercise stock, not the records of a real store."


@router.get("/inventory", response_model=list[InventoryOut])
def inventory(
    location: OptIdQuery = None, supply: OptIdQuery = None, risk: str | None = Query(None, pattern="^(CRITICAL|WARNING|NORMAL)$"), c: Ctx = Depends()
):
    """Inventory position, days of supply, predicted shortage and risk class for each location x supply."""
    if location and not repo.location_exists(c.db, location):
        raise HTTPException(404, f"unknown location {location}")
    if supply and not repo.supply_exists(c.db, supply):
        raise HTTPException(404, f"unknown supply {supply}")
    rows = [i for i in c.res.items if (not location or i.location_id == location) and (not supply or i.supply_id == supply) and (not risk or i.status == risk)]
    return [item_dict(i) for i in sorted(rows, key=inv_svc.by_cover)]


@router.get("/inventory/stock", response_model=list[StockOut])
def stock(db: Session = Depends(get_db)):
    """What every depot and base holds now, without risk figures."""
    return repo.list_stock(db)


@router.post("/inventory/entries")
def add_entry(body: StockEntryIn, request: Request, p: auth.Principal = Depends(auth.operator), db: Session = Depends(get_db)):
    """Save one delivery, issue or count together with who made it. Sending the same entry again returns the saved one."""
    ev = {
        "device_id": "MANUAL-ENTRY",
        "tag_id": "NO-TAG",
        "event_type": body.entry_type,
        "location_id": body.location_id,
        "supply_id": body.supply_id,
        "quantity": body.quantity,
        "note": body.note,
        "event_id": body.entry_id,
        "source": "manual",
        "recorded_by": p.username,
    }
    try:
        out = ingest(db, [ev])[0]
    except HTTPException as e:
        if not (isinstance(e.detail, dict) and e.detail["code"] == "DUPLICATE_EVENT"):
            raise
        row = repo.find_stock_entry(db, body.entry_id)
        saved = None if row is None else (row.event_type, row.location_id, row.supply_id, float(row.quantity), (row.payload or {}).get("recorded_by"))
        if saved != (body.entry_type, body.location_id, body.supply_id, body.quantity, p.username):
            raise HTTPException(
                409, detail={"code": "ENTRY_ID_REUSED", "detail": "This entry number was already used for a different entry. Nothing was changed."}
            ) from e
        return {
            "already_saved": True,
            "event_id": row.id,
            "event_time": row.event_time.isoformat(),
            "recorded_by": p.username,
            "simulated": True,
            "notice": ENTRY_NOTICE,
            "stock_before": float(row.stock_before),
            "stock_after": float(row.stock_after),
        }
    auth.audit(
        p.username,
        "stock_entry",
        "success",
        target=f"{body.location_id}/{body.supply_id}",
        ip=auth.get_client_ip(request),
        detail={"entry_type": body.entry_type, "quantity": body.quantity, "event_id": out["event_id"]},
    )
    return {**out, "already_saved": False, "recorded_by": p.username, "notice": ENTRY_NOTICE}


@router.get("/inventory/projection")
def projection(location: IdQuery, supply: IdQuery, c: Ctx = Depends()):
    """14-day stock projection against safety stock (scenario-aware)."""
    i = next((x for x in c.res.items if x.location_id == location and x.supply_id == supply), None)
    if i is None:
        raise HTTPException(404, "unknown location/supply pair")
    pts = [max(0.0, i.stock - i.scale * sum(i.fut[:j])) for j in range(15)]
    return {
        "location": location,
        "supply": supply,
        "days": list(range(15)),
        "projected_stock": [round(p, 1) for p in pts],
        "safety_stock": round(i.safety, 1),
        "days_left": None if i.days is None else round(i.days, 2),
        "status": i.status,
    }


@router.get("/alerts")
def alerts(c: Ctx = Depends()):
    """Baseline alerts are read from the `alerts` table (refreshed on startup, IoT updates and recompute);
    scenario alerts are derived live from the scenario-aware engine."""
    if c.p.is_baseline:
        rows, source = repo.stored_alerts(c.db, {l.id: l.route_feasible for l in c.res.locs}), "database"
    else:
        rows, source = [alert_dict(i) for i in sorted((i for i in c.res.items if i.status != "NORMAL"), key=inv_svc.by_cover)], "scenario"
    return {
        "source": source,
        "critical": sum(1 for r in rows if r["severity"] == "CRITICAL"),
        "warning": sum(1 for r in rows if r["severity"] == "WARNING"),
        "alerts": rows,
    }


@router.get("/inventory/risk-basis")
def risk_basis():
    """How every inventory risk estimate is produced: source, horizon, rules, limitations, and the status of the shortage-onset model."""
    res = ms.resolve_forecast()
    return {
        **inv_svc.risk_basis(),
        "forecast_model": {"model_id": res.model_id, "family": res.family, "fallback_reason": res.reason},
        "shortage_onset_model": ms.shortage_integration(),
    }
