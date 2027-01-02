"""Stock entered by a person: saved once, never cut to zero, and signed with who and when."""

import threading

import pytest
from app import models as m, repository as repo
from app.database import SessionLocal
from app.services import iot
from sqlalchemy import func, select

ENTRY = dict(entry_id="entry-0001-abcd", entry_type="COUNT", location_id="Base_04", supply_id="Medical", quantity=500)
URL = "/api/inventory/entries"


@pytest.fixture(autouse=True)
def _fresh_stock(request):
    if "client" not in request.fixturenames and "operator_client" not in request.fixturenames:
        yield
        return
    admin = request.getfixturevalue("client")
    admin.post("/api/iot/reset")
    yield
    admin.post("/api/iot/reset")


def _stock(loc="Base_04", sup="Medical"):
    with SessionLocal() as db:
        return float(db.scalar(select(m.InventoryRow.stock).where(m.InventoryRow.location_id == loc, m.InventoryRow.supply_id == sup)))


def _n_events():
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(m.IotEventRow))


def test_issuing_more_than_is_held_is_refused_only_for_a_manual_entry():
    with pytest.raises(iot.InsufficientStock) as e:
        iot.apply_event(100, "ISSUE", 101, allow_clip=False)
    assert e.value.held == 100
    assert iot.apply_event(100, "ISSUE", 100, allow_clip=False).after == 0
    assert iot.apply_event(100, "ISSUE", 101).clipped  # the scanner simulation keeps its behaviour


def test_the_same_count_sent_twice_is_saved_once_and_shows_who_and_when(operator_client, client):
    first, again = operator_client.post(URL, json=ENTRY), operator_client.post(URL, json=ENTRY)
    assert first.status_code == again.status_code == 200, (first.text, again.text)
    a, b = first.json(), again.json()
    assert a["already_saved"] is False and b["already_saved"] is True
    for k in ("event_id", "event_time", "stock_before", "stock_after", "recorded_by"):
        assert a[k] == b[k], k
    assert _stock() == 500 and _n_events() == 1
    ev = client.get("/api/iot/events").json()[0]
    assert (ev["source"], ev["recorded_by"], ev["event_type"], ev["stock_after"]) == ("manual", "t_operator", "COUNT", 500)
    assert ev["event_time"] == a["event_time"]


def test_a_repeat_after_later_changes_reports_the_first_result_and_changes_nothing(operator_client):
    first = operator_client.post(URL, json=ENTRY).json()
    operator_client.post(URL, json=dict(ENTRY, entry_id="entry-0002-abcd", entry_type="ISSUE", quantity=100))
    again = operator_client.post(URL, json=ENTRY).json()
    assert again["already_saved"] and again["stock_after"] == first["stock_after"] == 500 and _stock() == 400


def test_the_same_entry_sent_at_the_same_moment_is_saved_once(app_ctx, client):
    from fastapi.testclient import TestClient

    app, tokens = app_ctx
    s0, out = _stock(), []

    def worker():
        c = TestClient(app, raise_server_exceptions=False, headers={"Authorization": "Bearer " + tokens["t_operator"]})
        r = c.post(URL, json=dict(ENTRY, entry_type="RECEIVE", quantity=70))
        out.append((r.status_code, r.json().get("already_saved")))

    ts = [threading.Thread(target=worker) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(out) == [(200, False)] + [(200, True)] * 5
    assert _stock() == s0 + 70 and _n_events() == 1


@pytest.mark.parametrize("change", [{"quantity": 501}, {"entry_type": "RECEIVE"}, {"supply_id": "Water"}, {"location_id": "Depot_A"}])
def test_an_entry_id_cannot_be_reused_for_different_details(operator_client, change):
    operator_client.post(URL, json=ENTRY)
    before = _stock(), _n_events()
    r = operator_client.post(URL, json={**ENTRY, **change})
    assert r.status_code == 409 and r.json()["code"] == "ENTRY_ID_REUSED"
    assert (_stock(), _n_events()) == before


def test_another_persons_entry_id_is_not_reported_as_already_saved(operator_client, client):
    operator_client.post(URL, json=ENTRY)
    r = client.post(URL, json=ENTRY)
    assert r.status_code == 409 and "t_operator" not in r.text


def test_over_issue_is_refused_with_the_quantity_held(operator_client):
    held = _stock()
    r = operator_client.post(URL, json=dict(ENTRY, entry_type="ISSUE", quantity=held + 1))
    assert r.status_code == 409 and r.json()["code"] == "INSUFFICIENT_STOCK"
    assert f"{held:,.0f}" in r.json()["detail"]
    assert _stock() == held and _n_events() == 0
    assert operator_client.post(URL, json=dict(ENTRY, entry_type="ISSUE", quantity=held)).json()["stock_after"] == 0


def test_a_failure_half_way_saves_nothing_and_the_retry_works(operator_client, monkeypatch):
    held = _stock()

    def broken(*a, **k):
        raise RuntimeError("priorities could not be stored")

    with monkeypatch.context() as mp:
        mp.setattr(repo, "persist_baseline", broken)
        assert operator_client.post(URL, json=ENTRY).status_code == 500
    assert _stock() == held and _n_events() == 0
    assert operator_client.post(URL, json=ENTRY).json()["already_saved"] is False and _stock() == 500


def test_depots_can_be_updated_and_the_dispatch_plan_uses_the_new_stock(operator_client, client):
    r = operator_client.post(URL, json=dict(ENTRY, location_id="Depot_A", supply_id="Water", quantity=0))
    assert r.status_code == 200 and r.json()["item"] is None and r.json()["stock_after"] == 0
    held = {(x["location"], x["supply"]): x for x in client.get("/api/inventory/stock").json()}
    assert held[("Depot_A", "Water")]["stock"] == 0 and held[("Depot_A", "Water")]["kind"] == "DEPOT"
    assert held[("Base_04", "Medical")]["kind"] == "FORWARD"
    legs = [g for row in client.get("/api/allocation").json()["rows"] if row["supply"] == "Water" for g in row["legs"]]
    assert not [g for g in legs if g["depot"] == "Depot_A"]


@pytest.mark.parametrize(
    "bad",
    [
        {"entry_id": None},
        {"entry_id": "x"},
        {"quantity": -1},
        {"quantity": 1.25},
        {"quantity": 2_000_000},
        {"entry_type": "ISSUE", "quantity": 0},
        {"entry_type": "LOSE"},
        {"recorded_by": "someone_else"},
    ],
)
def test_invalid_entries_are_refused_and_nobody_can_sign_for_another_person(operator_client, bad):
    assert operator_client.post(URL, json={**ENTRY, **bad}).status_code == 422
    assert _n_events() == 0


def test_unknown_place_is_refused(operator_client):
    assert operator_client.post(URL, json=dict(ENTRY, location_id="Nowhere")).status_code == 404


def test_only_operators_may_enter_stock_and_names_are_hidden_from_signed_out_visitors(anon_client, viewer_client, operator_client):
    assert anon_client.post(URL, json=ENTRY).status_code == 401
    assert viewer_client.post(URL, json=ENTRY).status_code == 403
    operator_client.post(URL, json=dict(ENTRY, note="after stocktake"))
    ev = anon_client.get("/api/iot/events")
    assert ev.json()[0]["source"] == "manual" and ev.json()[0]["recorded_by"] is None and "t_operator" not in ev.text
    assert "t_operator" not in anon_client.get("/api/dashboard/summary").text
    assert viewer_client.get("/api/iot/events").json()[0]["recorded_by"] == "t_operator"


def test_the_scanner_simulation_is_still_recorded_as_a_simulation(operator_client, client):
    assert operator_client.post("/api/iot/simulate", json={"count": 2}).status_code == 200
    assert {e["source"] for e in client.get("/api/iot/events").json()} == {"scanner"}


def test_cross_location_duplicate_event_id_integrity_error_becomes_duplicate():
    """LOG-03: concurrent duplicate event_id on another item bypasses the row lock and hits iot_events_event_id_uq."""
    from types import SimpleNamespace
    from sqlalchemy.exc import IntegrityError

    def _run(constraint_name, key="entry-cross-loc-1"):
        row = SimpleNamespace(stock=250.0, updated_at=None)
        exc_orig = SimpleNamespace(diag=SimpleNamespace(constraint_name=constraint_name))
        rolled_back = False

        class _Savepoint:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                nonlocal rolled_back
                if exc_type is not None:
                    rolled_back = True
                return False

        class _FakeDB:
            def execute(self, *_a, **_k):
                return SimpleNamespace(scalar_one_or_none=lambda: row)

            def scalar(self, *_a, **_k):
                return 0  # simulates another location not yet committed when checked

            def begin_nested(self):
                return _Savepoint()

            def add(self, _rec):
                pass

            def flush(self):
                raise IntegrityError("INSERT INTO iot_events ...", {}, exc_orig)

        ev = {
            "device_id": "MANUAL-ENTRY",
            "tag_id": "NO-TAG",
            "event_type": "RECEIVE",
            "location_id": "Depot_A",
            "supply_id": "Water",
            "quantity": 10,
            "event_id": key,
            "source": "manual",
            "recorded_by": "t_operator",
        }
        try:
            repo.apply_iot_event(_FakeDB(), ev, commit=False)
        finally:
            assert rolled_back
            assert row.stock == 250.0 and row.updated_at is None

    with pytest.raises(repo.Duplicate, match="entry-cross-loc-1"):
        _run("iot_events_event_id_uq")
    with pytest.raises(IntegrityError):
        _run("some_other_constraint")
