from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..services import snapshot_cache
from ..services.domain import Params


ID_LIST = r"^([A-Za-z0-9_.-]{1,40}(,[A-Za-z0-9_.-]{1,40})*)?$"


def id_tuple(ids) -> tuple:
    return tuple(sorted({i for i in ids if i}))


def scenario(demand: float = Query(0.0, ge=0.0, le=0.5, description="demand increase, 0..0.5"),
             weather: float = Query(0.0, ge=0.0, le=1.0, description="weather severity, 0..1"),
             road: float = Query(0.0, ge=0.0, le=1.0, description="road degradation, 0..1"),
             vehicles: float = Query(1.0, ge=0.5, le=1.0, description="vehicle availability, 0.5..1"),
             closed_routes: str = Query("", pattern=ID_LIST, max_length=400, description="comma-separated routes that cannot be used"),
             closed_depots: str = Query("", pattern=ID_LIST, max_length=200, description="comma-separated depots out of use"),
             delay_days: float = Query(0.0, ge=0.0, le=7.0, description="extra days before any resupply arrives, 0..7")) -> Params:
    return Params(demand, weather, road, vehicles, id_tuple(closed_routes.split(",")), id_tuple(closed_depots.split(",")), delay_days)


def check_ids(snap, p: Params) -> None:
    """A misspelt route or depot must not look like a harmless disruption."""
    unknown = (set(p.closed_routes) - {r.id for r in snap.routes}) | (set(p.closed_depots) - {d.id for d in snap.depots})
    if unknown:
        raise HTTPException(422, f"unknown route or depot in the scenario: {', '.join(sorted(unknown))}")


class Ctx:
    """Per-request context: cached DB snapshot + scenario-aware engine result."""

    def __init__(self, db: Session = Depends(get_db), p: Params = Depends(scenario)):
        self.db, self.p = db, p
        if p.closed_routes or p.closed_depots:
            check_ids(snapshot_cache.get_snapshot(db), p)
        self.snap, self.res = snapshot_cache.get_or_load(db, p)


ID_PATTERN = r"^[A-Za-z0-9_.-]{1,40}$"
# identifiers (locations, supplies) are validated at the edge: no control characters, quotes or separators ever reach a query
IdQuery = Annotated[str, Query(pattern=ID_PATTERN, max_length=40)]
OptIdQuery = Annotated[str | None, Query(pattern=ID_PATTERN, max_length=40)]
IdPath = Annotated[str, Path(pattern=ID_PATTERN, max_length=40)]
