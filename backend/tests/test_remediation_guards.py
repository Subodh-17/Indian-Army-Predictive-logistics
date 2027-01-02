"""Regression tests for degraded forecast metadata and location insight selection (no DB required)."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from app.routers import forecast as fc_router
from app.routers import gis as gis_router
from app.services.domain import ND, NF


class _FakeDb:
    def scalars(self, stmt):
        text = str(stmt)
        if "FROM weather" in text:
            return [0.2] * (ND + NF)
        return [SimpleNamespace(weather_sensitivity=0.5)]

    def scalar(self, _stmt):
        return ND


def test_forecast_handles_missing_ml_artifact_metadata(monkeypatch):
    monkeypatch.setattr(fc_router.repo, "location_exists", lambda _db, _loc: True)
    monkeypatch.setattr(fc_router.repo, "supply_exists", lambda _db, _sup: True)
    monkeypatch.setattr(
        fc_router.repo,
        "forecast_series",
        lambda _db, _loc, _sup: {
            "actual": [100.0] * ND,
            "fit": [None] + [100.0] * (ND - 1),
            "fut": [100.0] * NF,
            "fut_lo": [90.0] * NF,
            "fut_hi": [110.0] * NF,
        },
    )
    monkeypatch.setattr(
        fc_router.repo,
        "forecast_meta",
        lambda _db, _loc, _sup: {"models": {"lightgbm-v1": 50}, "generated_at": datetime.now(timezone.utc)},
    )
    monkeypatch.setattr(fc_router.ms, "resolve_forecast", lambda: SimpleNamespace(adapter="plain", reason="missing"))
    monkeypatch.setattr(fc_router.ms, "forecaster", lambda: (None, "artifact missing at /opt/app/models"))

    out = fc_router.forecast(location=None, supply=None, horizon=7, db=_FakeDb())
    assert out["model"]["family"] == "machine_learning"
    assert out["model"]["id"] == "lightgbm-v1"
    assert "unavailable" in out["methodology"]["method"].lower()
    assert "/opt/app/models" not in out["methodology"]["method"]


def test_location_detail_picks_first_non_normal_item(monkeypatch):
    normal_low_cover = SimpleNamespace(location_id="Base_01", days=2.0, status="NORMAL", supply_id="Food")
    warning_higher_cover = SimpleNamespace(location_id="Base_01", days=4.0, status="WARNING", supply_id="Medical")
    loc = SimpleNamespace(id="Base_01", kind="FORWARD")
    ctx = SimpleNamespace(
        snap=SimpleNamespace(locations=[loc]),
        res=SimpleNamespace(items=[normal_low_cover, warning_higher_cover], routes_to=lambda _id: []),
        db=None,
    )
    monkeypatch.setattr(gis_router, "location_dict", lambda l, *_a: {"id": l.id})
    monkeypatch.setattr(gis_router, "item_dict", lambda i: {"supply": i.supply_id, "status": i.status})
    monkeypatch.setattr(gis_router, "why_at_risk", lambda *_a: {})
    monkeypatch.setattr(gis_router, "allocate", lambda *_a: object())
    monkeypatch.setattr(gis_router, "insight_dict", lambda item, *_a: {"supply": item.supply_id, "status": item.status})
    monkeypatch.setattr(gis_router, "route_dict", lambda *_a: {})

    out = gis_router.location_detail("Base_01", ctx)
    assert out["insight"] == {"supply": "Medical", "status": "WARNING"}

    ctx_empty = SimpleNamespace(
        snap=SimpleNamespace(locations=[loc]),
        res=SimpleNamespace(items=[], routes_to=lambda _id: []),
        db=None,
    )
    assert gis_router.location_detail("Base_01", ctx_empty)["insight"] is None
