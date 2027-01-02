"""Release gate T-1: `/api/dashboard/summary` must match the `DashboardSummary` TypeScript interface the dashboard is compiled against.

The expected shape is read from `frontend/src/types.ts` itself, not copied into this file, so the test fails when either side changes
without the other: a field the frontend declares but the API omits, a field the API sends that the frontend does not declare, or a
value of the wrong type (number/string/boolean/null, string-literal unions, arrays, tuples, nested objects).
"""

import re
from pathlib import Path

import pytest

TYPES_TS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "types.ts"

# `Loc` declares the union of depot and forward-location fields; the API sends each kind only its own (serializers.location_dict).
LOC_FORWARD_ONLY = {"n_critical", "n_warning", "n_normal", "min_days", "min_supply", "short_units", "demand_per_day", "best_route", "best_route_risk"}
LOC_DEPOT_ONLY = {"available_capacity"}


# ------------------------------------------------------------------------------------------------- a small reader for types.ts


def _split_top(s: str, seps: str) -> list[str]:
    """Split on any separator character that is not nested inside {} [] () <>."""
    out, depth, cur = [], 0, []
    for ch in s:
        if ch in "{[(<":
            depth += 1
        elif ch in "}])>":
            depth -= 1
        if depth == 0 and ch in seps:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur))
    return [p.strip() for p in out if p.strip()]


def _matching(s: str, start: int) -> int:
    """Index of the brace closing the one at `start`."""
    depth = 0
    for i in range(start, len(s)):
        depth += s[i] == "{"
        depth -= s[i] == "}"
        if depth == 0:
            return i
    raise ValueError("unbalanced braces in types.ts")


def parse_fields(body: str) -> dict[str, tuple[str, bool]]:
    """`{ a: string; b?: number | null }` body -> {"a": ("string", False), "b": ("number | null", True)}."""
    fields = {}
    for member in _split_top(body, ";\n"):
        name, _, typ = member.partition(":")
        name = name.strip()
        optional = name.endswith("?")
        fields[name.rstrip("?")] = (typ.strip(), optional)
    return fields


def parse_types(source: str) -> tuple[dict[str, dict], dict[str, str]]:
    interfaces, aliases = {}, {}
    for m in re.finditer(r"export interface (\w+)\s*\{", source):
        open_at = m.end() - 1
        interfaces[m.group(1)] = parse_fields(source[open_at + 1 : _matching(source, open_at)])
    for m in re.finditer(r"export type (\w+)\s*=\s*([^\n]+)", source):
        aliases[m.group(1)] = m.group(2).strip()
    return interfaces, aliases


class Contract:
    def __init__(self, source: str, relaxed: dict[str, set[str]] | None = None):
        self.interfaces, self.aliases = parse_types(source)
        self.relaxed = relaxed or {}  # interface name -> fields allowed to be absent (checked separately by the caller)

    def check(self, value, typ: str, path: str = "$") -> list[str]:
        typ = typ.strip()
        alts = _split_top(typ, "|")
        if len(alts) > 1:
            errors = [self.check(value, a, path) for a in alts]
            return [] if any(not e for e in errors) else [f"{path}: {value!r:.60} is none of {typ}"]
        if typ.endswith("[]"):
            if not isinstance(value, list):
                return [f"{path}: expected an array ({typ}), got {type(value).__name__}"]
            return [e for i, v in enumerate(value) for e in self.check(v, typ[:-2], f"{path}[{i}]")]
        if typ.startswith("{"):
            return self._object(value, parse_fields(typ[1 : _matching(typ, 0)]), path, None)
        if typ.startswith("["):
            items = _split_top(typ[1:-1], ",")
            if not isinstance(value, list) or len(value) != len(items):
                return [f"{path}: expected a {len(items)}-tuple {typ}"]
            return [e for i, (v, t) in enumerate(zip(value, items, strict=True)) for e in self.check(v, t, f"{path}[{i}]")]
        if typ.startswith("Record<"):
            return [] if isinstance(value, dict) else [f"{path}: expected an object ({typ})"]
        if typ.startswith("'"):
            return [] if value == typ.strip("'") else [f"{path}: expected {typ}, got {value!r}"]
        if typ in self.aliases:
            return self.check(value, self.aliases[typ], path)
        if typ in self.interfaces:
            return self._object(value, self.interfaces[typ], path, typ)
        ok = {
            "string": lambda v: isinstance(v, str),
            "boolean": lambda v: isinstance(v, bool),
            "null": lambda v: v is None,
            "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
        }
        if typ not in ok:
            raise AssertionError(f"{path}: the contract reader does not understand the type {typ!r}; extend Contract.check")
        return [] if ok[typ](value) else [f"{path}: expected {typ}, got {value!r:.60}"]

    def _object(self, value, fields, path, name) -> list[str]:
        if not isinstance(value, dict):
            return [f"{path}: expected an object, got {type(value).__name__}"]
        may_be_absent = self.relaxed.get(name, set())
        errors = [f"{path}: field {k!r} is sent by the API but not declared in types.ts" for k in value if k not in fields]
        for k, (t, optional) in fields.items():
            if k in value:
                errors += self.check(value[k], t, f"{path}.{k}")
            elif not optional and k not in may_be_absent:
                errors.append(f"{path}: field {k!r} is declared in types.ts but missing from the response")
        return errors


@pytest.fixture(scope="module")
def contract():
    return Contract(TYPES_TS.read_text(encoding="utf-8"), relaxed={"Loc": LOC_FORWARD_ONLY | LOC_DEPOT_ONLY})


# ------------------------------------------------------------------------------------------------- the reader itself (no database)


def test_types_ts_declares_the_summary_payload(contract):
    summary = contract.interfaces["DashboardSummary"]
    assert {"decisions", "locations", "routes", "inventory_matrix", "vehicles", "transport", "recent_events", "freshness", "model"} <= set(summary)
    assert summary["decisions"] == ("DecisionItem[]", False)
    assert contract.interfaces["Route"]["blocked_reason"] == ("string", True)
    assert contract.aliases["Status"] == "'NORMAL' | 'WARNING' | 'CRITICAL'"


def test_the_reader_reports_missing_undeclared_and_mistyped_fields(contract):
    good = {"available_units": 1, "committed_units": 2, "short_units": 0, "total_need_units": 3, "unmet_units": 1, "capacity_left_units": 0.5}
    assert contract.check(good, "TransportSummary") == []
    missing = {k: v for k, v in good.items() if k != "unmet_units"}
    assert any("'unmet_units' is declared" in e for e in contract.check(missing, "TransportSummary"))
    assert any("'surplus' is sent" in e for e in contract.check({**good, "surplus": 1}, "TransportSummary"))
    assert contract.check({**good, "short_units": "0"}, "TransportSummary")
    assert contract.check({**good, "short_units": True}, "TransportSummary")
    assert contract.check("WARNING", "Status") == [] and contract.check("ok", "Status")
    assert contract.check([[1.0, 2.0]], "[number, number][]") == [] and contract.check([[1.0]], "[number, number][]")
    assert contract.check({"id": "x", "family": "f", "fallback_reason": None}, "{ id: string; family: string; fallback_reason: string | null }") == []


# ------------------------------------------------------------------------------------------------- the handler on seed data (no database)


def test_summary_handler_output_matches_the_contract_without_a_database(snap, contract, monkeypatch):
    """The same handler the endpoint runs, on the seed scenario, with only its four direct database reads stubbed (their real shapes
    are covered by the PostGIS test below), so the contract is enforced in the unit job too."""
    import json
    import types

    from app.routers import decision
    from app.services import engine
    from app.services.domain import Params

    event = {
        "id": 1,
        "event_time": "2026-01-01T00:00:00+00:00",
        "device_id": "d",
        "tag_id": "t",
        "event_type": "RECEIVE",
        "location_id": "Base_04",
        "supply_id": "Medical",
        "quantity": 1.0,
        "stock_before": 1.0,
        "stock_after": 2.0,
        "simulated": True,
        "clipped_at_zero": False,
    }
    monkeypatch.setattr(decision.repo, "route_geo_lengths", lambda db: {})
    monkeypatch.setattr(decision.repo, "forecast_meta", lambda db, *a, **k: {"models": {"ets": 1}, "generated_at": None})
    monkeypatch.setattr(decision.repo, "data_freshness", lambda db: {"history_through": None, "last_inventory_event_at": None, "forecasts_generated_at": None})
    monkeypatch.setattr(decision.repo, "list_iot_events", lambda db, limit=50: [event])

    ctx = types.SimpleNamespace(res=engine.compute(snap, Params()), snap=snap, db=None)
    data = json.loads(json.dumps(decision.dashboard_summary(limit=20, c=ctx), default=str))
    errors = contract.check(data, "DashboardSummary")
    assert not errors, "\n".join(errors[:25])
    assert data["decisions"] and data["locations"] and data["routes"] and data["inventory_matrix"] and data["vehicles"]
    plan = data["transport"]
    assert sum(s["need"] for s in plan["by_supply"]) == plan["total_need_units"] and sum(s["allocated"] for s in plan["by_supply"]) == plan["committed_units"]
    assert plan["critical_below_minimum"] == [] and all(d["legs"] for d in data["decisions"] if d["status"] == "CRITICAL")


# ------------------------------------------------------------------------------------------------- the live endpoint (PostGIS)


def test_dashboard_summary_matches_the_typescript_contract(client, anon_client, contract):
    body = {"device_id": "ESP32-SIM-01", "tag_id": "RFID-SIM-4001", "event_type": "RECEIVE", "location_id": "Base_04", "supply_id": "Medical", "quantity": 1}
    assert client.post("/api/iot/update", json=body).status_code == 200  # so recent_events has an element to check

    for c in (anon_client, client):  # evaluator (signed out) and administrator
        r = c.get("/api/dashboard/summary", params={"limit": 20})
        assert r.status_code == 200, r.text
        data = r.json()
        errors = contract.check(data, "DashboardSummary")
        assert not errors, "\n".join(errors[:25])

        assert data["decisions"] and data["locations"] and data["routes"] and data["inventory_matrix"] and data["vehicles"] and data["recent_events"]
        assert len(data["decisions"]) <= 20
        for loc in data["locations"]:  # the kind-specific Loc fields relaxed above
            present = set(loc)
            if loc["kind"] == "DEPOT":
                assert LOC_DEPOT_ONLY <= present and not (LOC_FORWARD_ONLY & present), loc["id"]
            else:
                assert LOC_FORWARD_ONLY <= present and not (LOC_DEPOT_ONLY & present), loc["id"]


def test_dashboard_summary_honours_the_limit_bounds(anon_client):
    assert len(anon_client.get("/api/dashboard/summary", params={"limit": 1}).json()["decisions"]) == 1
    assert anon_client.get("/api/dashboard/summary", params={"limit": 0}).status_code == 422
    assert anon_client.get("/api/dashboard/summary", params={"limit": 21}).status_code == 422
