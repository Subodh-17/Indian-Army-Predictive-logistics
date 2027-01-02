"""Measure the ground and the scenario days' weather along the routes, and write app/data/route_conditions.json.

    cd backend && python scripts/build_route_conditions.py      (about two minutes: the free service allows 600 points a minute)

Ground: 33 points along each route and one 125 m to each side, from the Copernicus DEM GLO-90. The cross slope is the height difference between the
two sides over 250 m, which is how the Indian Roads Congress classifies terrain. The height model has one value per 90 m, so short steep banks are missed.
Weather: daily rain and strongest gust at the start, the middle and the end of each route, from the Open-Meteo archive.
"""

import json
import math
import sys
import time
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.seed_data import routes  # noqa: E402
from app.services.domain import T0  # noqa: E402
from app.services.route_conditions import DATA, http_json, weather_url, worst_by_day  # noqa: E402

POINTS, SIDE_KM, KM_PER_DEG = 33, 0.125, 111.2
ELEVATION_URL = "https://api.open-meteo.com/v1/elevation"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"


def along(coords, n):
    """n evenly spaced points on the line, each with its unit vector to the side: (lat, lon, north, east)."""
    legs = [(KM_PER_DEG * (b[0] - a[0]), KM_PER_DEG * math.cos(math.radians(a[0])) * (b[1] - a[1])) for a, b in zip(coords, coords[1:], strict=False)]
    lengths = [math.hypot(*v) for v in legs]
    out = []
    for i in range(n):
        s, j = sum(lengths) * i / (n - 1), 0
        while j < len(legs) - 1 and s > lengths[j]:
            s, j = s - lengths[j], j + 1
        f = min(1.0, s / lengths[j])
        (a, b), (north, east) = (coords[j], coords[j + 1]), legs[j]
        out.append((a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1]), -east / lengths[j], north / lengths[j]))
    return out


def main():
    days = [T0.date() + timedelta(days=k) for k in range(3)]
    out = {}
    for r in routes():
        line = along(r.coords, POINTS)
        sides = [
            (la + k * SIDE_KM * n / KM_PER_DEG, lo + k * SIDE_KM * e / (KM_PER_DEG * math.cos(math.radians(la)))) for la, lo, n, e in line for k in (-1, 0, 1)
        ]
        z = http_json(f"{ELEVATION_URL}?latitude={','.join(f'{p[0]:.5f}' for p in sides)}&longitude={','.join(f'{p[1]:.5f}' for p in sides)}")["elevation"]
        slopes = [abs(z[3 * i + 2] - z[3 * i]) / (2000 * SIDE_KM) * 100 for i in range(POINTS)]
        points = [[round(line[i][0], 4), round(line[i][1], 4)] for i in (0, POINTS // 2, POINTS - 1)]
        weather = worst_by_day(http_json(weather_url(ARCHIVE_URL, points, f"start_date={days[0]}&end_date={days[-1]}")))
        out[r.id] = {
            "coords": [list(c) for c in r.coords],
            "elevation_min_m": round(min(z[1::3])),
            "elevation_max_m": round(max(z[1::3])),
            "cross_slope_mean_pct": round(sum(slopes) / POINTS, 1),
            "cross_slope_max_pct": round(max(slopes), 1),
            "weather_points": points,
            "scenario_days": weather,
        }
        print(r.id, {k: v for k, v in out[r.id].items() if k not in ("coords", "weather_points")}, flush=True)
        time.sleep(11)
    DATA.parent.mkdir(exist_ok=True)
    DATA.write_text(
        json.dumps(
            {
                "fetched": date.today().isoformat(),
                "elevation": "Copernicus DEM GLO-90 through Open-Meteo",
                "weather": "Open-Meteo archive, CC BY 4.0",
                "routes": out,
            },
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
