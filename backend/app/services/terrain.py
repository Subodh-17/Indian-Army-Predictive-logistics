"""Terrain, weather and road effects on route speed, ETA and risk.

The class limits for ground and rain are published ones. The ratings 0..1 given to them, the gust limits and the effects on speed and risk are
assumptions of this application and were not measured on real convoys."""
from __future__ import annotations

from bisect import bisect_right

from .domain import clamp

ELEVATION_LABELS = ["Low (<500 m)", "Moderate (500-1,500 m)", "High (1,500-3,000 m)", "Very high (>3,000 m)"]
TERRAIN_CLASSES = ["Plain", "Rolling", "Mountainous", "Steep"]      # Indian Roads Congress, IRC:73: cross slope up to 10, 25, 60 % and above
CROSS_SLOPE_LIMITS = (10, 25, 60)
# Rating per day: 0.25 for each class passed. Rain in mm a day: the moderate, heavy, very heavy and extremely heavy classes of the India Meteorological
# Department. Gusts in km/h: where the Beaufort scale has strong breeze (no effect yet), near gale, gale, storm and hurricane.
RAIN_LIMITS = (0, 15.6, 64.5, 115.6, 204.5)
GUST_LIMITS = (39, 50, 62, 89, 118)


def terrain_class(cross_slope_pct: float) -> str:
    return TERRAIN_CLASSES[sum(cross_slope_pct > x for x in CROSS_SLOPE_LIMITS)]


def difficulty(cross_slope_pct: float) -> float:
    """Terrain difficulty 0..1: 1 where the ground becomes "Steep"."""
    return min(1.0, cross_slope_pct / CROSS_SLOPE_LIMITS[-1])


def elevation_band(metres: float) -> int:
    return bisect_right((500, 1500, 3000), metres)


def _between(x: float, limits: tuple) -> float:
    i = bisect_right(limits, x) - 1
    if i < 0:
        return 0.0
    if i >= len(limits) - 1:
        return 1.0
    return (i + (x - limits[i]) / (limits[i + 1] - limits[i])) / (len(limits) - 1)


def weather_index(rain_mm: float, gust_kmh: float) -> float:
    """Weather index 0..1 of one day: the worse of rain and wind."""
    return max(_between(rain_mm, RAIN_LIMITS), _between(gust_kmh, GUST_LIMITS))


def terrain_risk(difficulty: float, elevation_band: int) -> float:
    """Terrain risk score 0..1 = 0.7 * difficulty + 0.3 * elevation_band / 3."""
    return 0.7 * difficulty + 0.3 * elevation_band / 3


def route_weather_risk(weather: float, terr_risk: float) -> float:
    """Weather risk on a route: the weather index, amplified by terrain exposure."""
    return weather * (0.5 + 0.5 * terr_risk)


def effective_speed(nominal: float, road: float, terr_risk: float, weather_risk: float) -> float:
    """Effective convoy speed (km/h). Road, terrain and weather each reduce nominal speed; floor 8 km/h."""
    v = nominal * (1 - 0.45 * road) * (1 - 0.35 * terr_risk) * (1 - 0.3 * weather_risk)
    return max(v, 8.0)


def route_risk(road: float, weather_risk: float, terr_risk: float, distance_km: float) -> float:
    """Route risk 0..1 = 0.25 road + 0.25 weather + 0.30 terrain + 0.20 distance factor."""
    return clamp(0.25 * road + 0.25 * weather_risk + 0.30 * terr_risk + 0.20 * min(1.0, distance_km / 160), 0, 1)


def road_label(road: float) -> str:
    return "Good" if road < 0.25 else "Fair" if road < 0.5 else "Poor"


def risk_level(r: float) -> str:
    return "LOW" if r < 0.3 else "MODERATE" if r < 0.5 else "HIGH"
