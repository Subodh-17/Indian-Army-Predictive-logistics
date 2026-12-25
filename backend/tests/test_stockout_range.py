"""Earliest and latest stock-out: the same rule as the expected date, with use at the top or the bottom of its forecast range."""
import dataclasses

import pytest
from app.serializers import item_dict
from app.services import engine, forecasting as F, inventory as inv
from app.services.domain import NF, Params


def test_range_brackets_the_expected_date():
    assert inv.stockout_range(1000, 80, 125) == (8.0, 12.5)
    assert inv.stockout_range(0, 80, 125) == (0, 0)                  # already empty


def test_no_date_is_given_beyond_the_forecast():
    assert inv.stockout_range(1000, 0, 0) == (None, None)            # no use at all
    assert inv.stockout_range(1000, 0, 100) == (10, None)            # the bottom of the range may be no use
    assert inv.stockout_range(1000, 20, 40) == (25, None)            # 50 days is beyond the 30-day forecast
    assert inv.stockout_range(1000, 5, 10) == (None, None)
    assert inv.stockout_range(100 * NF, 100, 100) == (NF, NF)        # the last forecast day still counts


def test_mean_range_never_excludes_the_forecast_and_is_never_negative():
    assert F.mean_range([10.0] * 7, [[-5, 30]] * 7) == (0, 30)
    assert F.mean_range([10.0] * 7, [[12, 15]] * 7) == (10, 15)      # a trained model's range can miss its own forecast
    assert F.mean_range([10.0] * 7, [[4, 9]] * 7) == (4, 10)


@pytest.mark.parametrize("params", [Params(), Params(demand=0.5, weather=1.0)])
def test_every_position_is_ordered_and_keeps_its_status(snap, params):
    for i in engine.compute(snap, params).items:
        lo, hi = (float("inf") if d is None else d for d in (i.earliest, i.latest))
        assert lo <= hi and (i.earliest is None or i.earliest <= i.days) and (i.latest is None or i.days <= i.latest)
        assert i.status == inv.classify(i.days, i.lead, i.stock, i.safety), "the range never changes the status"
    assert any(i.earliest < i.days < i.latest for i in engine.compute(snap, params).items if i.latest is not None)


def test_the_reason_names_what_raised_the_status(snap):
    basis = lambda days, lead, stock, safety: inv.status_basis(inv.classify(days, lead, stock, safety), days, lead)
    assert basis(2.9, 1.0, 500, 100) == "expected_date"
    assert basis(5.0, 4.5, 50, 100) == "expected_date"
    assert basis(4.0, 1.5, 50, 100) == "expected_date"
    assert basis(9.0, 1.5, 50, 100) == "safety_stock"
    assert basis(None, 1.5, 50, 100) == "safety_stock"
    assert basis(9.0, 1.5, 500, 100) is None


def _dict(snap, **change):
    snap.positions[0] = dataclasses.replace(snap.positions[0], **change)
    return item_dict(engine.compute(snap, Params()).items[0])


def test_api_figures_at_the_edges(snap):
    d = _dict(snap, stock=0)
    assert (d["days_earliest"], d["days_left"], d["days_latest"]) == (0, 0, 0) and d["stockout_earliest"] == d["stockout_latest"] == d["stockout_date"]
    d = _dict(snap, stock=500, f7=0, f7_range=(0, 0))
    assert [d[k] for k in ("days_left", "days_earliest", "days_latest", "stockout_earliest", "stockout_latest")] == [None] * 5


def test_api_range_uses_the_same_daily_range_as_the_forecast_page(client):
    items = client.get("/api/inventory").json()
    assert all(i["status_basis"] == (None if i["status"] == "NORMAL" else i["status_basis"]) for i in items)
    i = next(x for x in items if x["days_latest"] is not None and x["stock"] > 0)
    days = client.get("/api/forecast", params={"location": i["location"], "supply": i["supply"], "horizon": 7}).json()["forecast"]
    lo, hi = (sum(d[k] for d in days) / 7 for k in ("lo", "hi"))
    assert i["days_earliest"] == pytest.approx(i["stock"] / hi, abs=0.02) and i["days_latest"] == pytest.approx(i["stock"] / lo, abs=0.02)
    assert i["days_earliest"] < i["days_left"] < i["days_latest"] and i["stockout_earliest"] <= i["stockout_date"] <= i["stockout_latest"]


def test_the_method_and_its_limits_are_stated():
    text = " ".join(inv.risk_basis()["limitations"])
    assert "earliest and latest" in text and "not a probability" in text and "expected date" in text
