"""Measured terrain and weather for the routes, in place of the scenario's invented values.

Terrain and the archive weather of the scenario's days come from app/data/route_conditions.json (made by scripts/build_route_conditions.py).
Today's weather is asked from Open-Meteo when somebody opens it. It is shown next to the plan and never changes it: the scenario has its own date.
The places and the roads stay fictional. A route is a line between its points, so the ground is real and the road on it is not.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

from . import routing, terrain as T
from .domain import Params, Route

log = logging.getLogger("logistics.route_conditions")

DATA = Path(__file__).resolve().parent.parent / "data" / "route_conditions.json"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
LIVE_DAYS = 3
LIVE_TTL_S, RETRY_AFTER_FAILURE_S = 3600.0, 60.0


class LiveWeatherUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=1)
def measured() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))["routes"]


def _for(route: Route) -> dict | None:
    """The measurement of this route, only while the route still runs where it was measured."""
    m = measured().get(route.id)
    return m if m and [[round(a, 5), round(b, 5)] for a, b in route.coords] == m["coords"] else None


def apply(routes: list) -> list:
    """The same routes with measured terrain and archive weather. A route without a measurement keeps its scenario values."""
    out = []
    for r in routes:
        m = _for(r)
        if m is None:
            out.append(r)
            continue
        band = T.elevation_band(m["elevation_max_m"])
        days = m["scenario_days"].values()
        out.append(
            replace(
                r,
                terrain_type=T.terrain_class(m["cross_slope_mean_pct"]),
                terrain_difficulty=T.difficulty(m["cross_slope_mean_pct"]),
                elevation_band=band,
                elevation_label=T.ELEVATION_LABELS[band],
                elevation_range_m=(m["elevation_min_m"], m["elevation_max_m"]),
                weather=sum(T.weather_index(d["rain_mm"], d["gust_kmh"]) for d in days) / len(days),
            )
        )
    return out


# ------------------------------------------------------------------------------------------------ today's weather
def http_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "predictive-logistics/1.0"})
    with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310 - fixed https address
        return json.load(r)


def weather_url(base: str, points: list, extra: str) -> str:
    return (
        f"{base}?latitude={','.join(str(p[0]) for p in points)}&longitude={','.join(str(p[1]) for p in points)}"
        f"&daily=precipitation_sum,wind_gusts_10m_max&timezone=Asia%2FKolkata&{extra}"
    )


def worst_by_day(answers: list) -> dict:
    """{day: the most rain and the strongest gust at any of the points}. A missing value is an error, not calm weather."""
    out = {}
    for i, day in enumerate(answers[0]["daily"]["time"]):
        out[day] = {
            "rain_mm": max(float(a["daily"]["precipitation_sum"][i]) for a in answers),
            "gust_kmh": max(float(a["daily"]["wind_gusts_10m_max"][i]) for a in answers),
        }
    return out


_lock = threading.Lock()
_live: dict = {"at": None, "days": None, "fetched": None}


def _live_days() -> tuple:
    """({route id: {day: weather}}, time of the request). One request an hour at most, and one a minute after a failure."""
    with _lock:
        age = None if _live["at"] is None else time.monotonic() - _live["at"]
        if age is not None and age < (LIVE_TTL_S if _live["days"] else RETRY_AFTER_FAILURE_S):
            if _live["days"]:
                return _live["days"], _live["fetched"]
            raise LiveWeatherUnavailable
        _live.update(at=time.monotonic(), days=None)
        ids = sorted(measured())
        try:
            answers = http_json(weather_url(FORECAST_URL, [p for i in ids for p in measured()[i]["weather_points"]], f"forecast_days={LIVE_DAYS}"))
            n = len(answers) // len(ids)
            days = {i: worst_by_day(answers[k * n : (k + 1) * n]) for k, i in enumerate(ids)}
        except Exception as e:  # noqa: BLE001 - any network or format problem means "no live weather", which the page says
            log.warning("live weather unavailable: %s", type(e).__name__)
            raise LiveWeatherUnavailable from e
        _live.update(days=days, fetched=time.time())
        return days, _live["fetched"]


def reset_live() -> None:
    with _lock:
        _live.update(at=None, days=None, fetched=None)


def live(routes: list) -> tuple:
    """([per route: its days, the worst day's index, travel time in that weather], time of the request)."""
    days, fetched = _live_days()
    out = []
    for r in routes:
        if _for(r) is None:
            continue
        by_day = [{"date": d, **w, "index": round(T.weather_index(w["rain_mm"], w["gust_kmh"]), 3)} for d, w in days[r.id].items()]
        worst = max(d["index"] for d in by_day)
        out.append(
            {"route": r.id, "days": by_day, "index": worst, "level": T.risk_level(worst), "eta_h": round(routing.evaluate_route(r, worst, Params()).eta, 2)}
        )
    return out, fetched
