"""Measured terrain and weather on the routes: the class limits, when a measurement applies, and the live forecast. No test asks the real service."""

from dataclasses import replace
from datetime import timedelta

import pytest

from app import seed_data
from app.services import engine, route_conditions as rc, terrain as T
from app.services.domain import T0, Params


@pytest.fixture(autouse=True)
def fresh():
    rc.reset_live()
    yield
    rc.reset_live()


def test_terrain_classes_follow_the_indian_roads_congress_limits():
    assert [T.terrain_class(x) for x in (0, 10, 10.1, 25, 25.1, 60, 60.1)] == ["Plain", "Plain", "Rolling", "Rolling", "Mountainous", "Mountainous", "Steep"]
    assert [T.difficulty(x) for x in (0, 30, 60, 90)] == [0, 0.5, 1, 1]
    assert [T.elevation_band(x) for x in (499, 500, 1500, 3000)] == [0, 1, 2, 3]


def test_weather_index_is_the_worse_of_rain_and_wind():
    assert [T.weather_index(mm, 0) for mm in (0, 15.6, 64.5, 115.6, 204.5, 400)] == [0, 0.25, 0.5, 0.75, 1, 1]
    assert [T.weather_index(0, g) for g in (0, 39, 50, 62, 89, 118, 200)] == [0, 0, 0.25, 0.5, 0.75, 1, 1]
    assert T.weather_index(64.5, 50) == 0.5 and T.weather_index(7.8, 0) == pytest.approx(0.125)


def test_every_scenario_route_is_measured_on_the_scenario_days():
    days = [(T0.date() + timedelta(days=k)).isoformat() for k in range(3)]
    for before, after in zip(seed_data.routes(), rc.apply(seed_data.routes()), strict=True):
        assert list(rc.measured()[before.id]["scenario_days"]) == days
        low, high = after.elevation_range_m
        assert low < high and after.elevation_band == T.elevation_band(high) and 0 <= after.weather <= 1
        assert (after.coords, after.distance_km, after.road_condition) == (before.coords, before.distance_km, before.road_condition)


def test_a_route_that_runs_elsewhere_keeps_its_own_values():
    r = seed_data.routes()[0]
    moved = replace(r, coords=((10.0, 77.0), (10.5, 77.5)))
    assert rc.apply([moved, replace(r, id="R99")]) == [moved, replace(r, id="R99")]


def test_the_measured_weather_sets_the_baseline_and_the_scenario_control_adds_to_it(snap):
    m = replace(snap, routes=rc.apply(snap.routes))
    assert engine.weather_now(m) == pytest.approx(sum(r.weather for r in m.routes) / len(m.routes))
    calm, storm = engine.compute(m, Params()), engine.compute(m, Params(weather=1))
    assert storm.weather == pytest.approx(0.9) and all(s.eta > c.eta for c, s in zip(calm.routes, storm.routes, strict=True))


def _answers(rain):
    n = sum(len(m["weather_points"]) for m in rc.measured().values())
    return [
        {"daily": {"time": ["2027-01-01", "2027-01-02"], "precipitation_sum": [0.0, rain if k == 1 else 0.0], "wind_gusts_10m_max": [20.0, 30.0]}}
        for k in range(n)
    ]


def test_live_weather_is_asked_once_and_reports_the_worst_point(client, monkeypatch):
    asked = []
    monkeypatch.setattr(rc, "http_json", lambda url: asked.append(url) or _answers(115.6))
    plan = client.get("/api/routes").json()
    rows = client.get("/api/routes/live-weather").json()["routes"]
    assert client.get("/api/routes/live-weather").json()["routes"] == rows and len(asked) == 1
    assert [r["route"] for r in rows] == [r["id"] for r in plan]
    assert rows[0]["days"][1]["rain_mm"] == 115.6 and rows[0]["index"] == 0.75 and rows[1]["index"] == 0  # the rain falls on the first route only
    assert rows[0]["eta_h"] > plan[0]["eta_h"] and client.get("/api/routes").json() == plan  # shown, not used by the plan


@pytest.mark.parametrize("answer", [OSError("no network"), [], _answers(None)], ids=["offline", "empty", "missing value"])
def test_live_weather_that_fails_says_so_and_is_not_repeated_at_once(client, monkeypatch, answer):
    asked = []

    def ask(url):
        asked.append(url)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(rc, "http_json", ask)
    for _ in range(2):
        r = client.get("/api/routes/live-weather")
        assert r.status_code == 503 and "The plan is not affected" in r.json()["detail"]
    assert len(asked) == 1


def test_the_api_gives_the_measured_ground(client):
    r07 = next(r for r in client.get("/api/routes").json() if r["id"] == "R07")
    assert r07["terrain"]["type"] == "Plain" and r07["terrain"]["elevation_range_m"] == [482, 609]
