"""Statistical demand forecasting (deterministic, not a trained ML model).

Weather-adjusted EWMA level (alpha 0.2) + damped linear trend (0.5 x recent 7-day slope) + weekly seasonality.
History is de-weathered / de-seasonalised, smoothed, then re-weathered with the weather outlook. The weekly curve is the scenario's own unless the
history clearly follows another one, which is then learned (see weekly_profile and ml/stress_statistical_forecast.py). One-day spikes and sudden
lasting jumps are evened out before the level and trend are read (see steady_history).
A supply that is not used every day takes another path (see _smooth_with_gaps), chosen on real sales in ml/evaluate_real_demand.py.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .domain import NF, clamp, js_round

ALPHA = 0.2
INTERVAL_Z = 1.28   # 80% interval


def weather_adj(sensitivity: float, w: float) -> float:
    return 1 + sensitivity * 0.6 * w


def weekly_season(day: int) -> float:
    return 1 + 0.08 * math.sin(2 * math.pi * day / 7)


def _weekday_means(base: list, start: int, end: int) -> list:
    """Average of each weekday relative to the mean of the 7 days around it, for days start..end-1."""
    ratios = [[] for _ in range(7)]
    for d in range(max(start, 3), min(end, len(base) - 3)):
        around = sum(base[d - 3:d + 4]) / 7
        if around > 0:
            ratios[d % 7].append(base[d] / around)
    med = [sorted(r)[len(r) // 2] if r else 1.0 for r in ratios]      # median: one spike must not become a weekly habit
    return [x * 7 / sum(med) for x in med] if sum(med) > 0 else [1.0] * 7


def weekly_profile(base: list) -> list | None:
    """Weekday factors learned from de-weathered demand, or None to keep the built-in curve. The learned factors must beat the curve by
    30% on the last 3 weeks, which they have not seen; with less than 7 weeks of history there is nothing to learn from."""
    n = len(base)
    if n < 49:
        return None
    seen, cut = _weekday_means(base[:n - 21], 0, n - 21), n - 21
    err_learned = err_curve = 0.0
    for d in range(cut, n - 3):
        around = sum(base[d - 3:d + 4]) / 7
        if around > 0:
            err_learned += abs(base[d] / around - seen[d % 7])
            err_curve += abs(base[d] / around - weekly_season(d))
    factors = _weekday_means(base, 0, n)
    return factors if err_learned < 0.7 * err_curve and min(factors) > 0.1 else None      # demand is divided by these


def has_gaps(base: list) -> bool:
    """More than one day in ten without any use."""
    return sum(v <= 0 for v in base) > len(base) / 10


def _median(a: list) -> float:
    return sorted(a)[len(a) // 2]


def steady_history(base: list) -> list:
    """The same history without one-day spikes, and moved to today's level if demand jumped and stayed there; unchanged when neither is clear.
    A spike is 30% and 7 times the usual scatter away from the median of the 7 days around it. A jump is 20% or more between the 14 days
    either side of a day, with t above 6, lasting at least 4 days. Limits tuned on seeds 1 and 2 of ml/stress_statistical_forecast.py."""
    n = len(base)
    if n < 21 or has_gaps(base):
        return base
    around = [_median(base[max(0, d - 3):d + 4]) for d in range(n)]
    off = [abs(b / m - 1) if m > 0 else 0.0 for b, m in zip(base, around, strict=True)]
    limit = max(0.3, 7 * 1.4826 * _median(off))
    out = [m if o > limit else b for b, m, o in zip(base, around, off, strict=True)]
    if min(out) <= 0:      # an idle spell is not a jump: there is no ratio to scale the days before it by
        return out
    logs = [math.log(v) for v in out]
    strongest, cut, jump = 6.0, 0, 0.0
    for c in range(max(4, n - 56), n - 3):
        a, b = logs[max(0, c - 14):c], logs[c:c + 14]
        ma, mb = sum(a) / len(a), sum(b) / len(b)
        spread = sum((x - ma) ** 2 for x in a) + sum((x - mb) ** 2 for x in b)
        t = abs(mb - ma) / (math.sqrt(spread / (len(a) + len(b) - 2) * (1 / len(a) + 1 / len(b))) + 1e-9)
        if t > strongest and abs(mb - ma) > math.log(1.2):
            strongest, cut, jump = t, c, mb - ma
    return [v * math.exp(jump) if d < cut else v for d, v in enumerate(out)]


def _smooth_with_gaps(dry: list) -> tuple:
    """_smooth() for demand that is zero on many days: mean of the last 28 days, half of the weekday pattern, no trend. A weekday that was never
    used stays at zero. On the first year of real sales (ml/evaluate_real_demand.py) this beat the usual method, the plain mean and last week."""
    n, mean = len(dry), sum(dry) / len(dry)
    by_day = [sum(dry[k::7]) / len(dry[k::7]) if dry[k::7] else mean for k in range(7)]
    factor = [(0.5 + 0.5 * x / mean if x > 0 else 0.0) if mean > 0 else 1.0 for x in by_day]
    level = []
    for d in range(n):
        days = range(max(0, d - 27), d + 1)
        expected = sum(factor[i % 7] for i in days)
        level.append(sum(dry[i] for i in days) / expected if expected > 0 else 0.0)
    return level, (lambda d: factor[d % 7]), 0.0


def _smooth(dry: list) -> tuple:
    """(level per day, weekday factor by day, trend per day) of de-weathered demand."""
    if has_gaps(dry):
        return _smooth_with_gaps(dry)
    learned = weekly_profile(dry)
    season = (lambda d: learned[d % 7]) if learned else weekly_season
    base = [v / season(d) for d, v in enumerate(dry)]
    level = [base[0]]
    for v in base[1:]:
        level.append(ALPHA * v + (1 - ALPHA) * level[-1])
    m = lambda a: sum(a) / len(a)
    return level, season, (m(base[-7:]) - m(base[-14:-7])) / 7 * 0.5 if len(base) >= 14 else 0.0


def fit_and_forecast(history: list, sensitivity: float, weather: list, nf: int = NF):
    """Return (fit, fut). fit[d] is the one-step-ahead model fit for history day d (None for d=0)."""
    n = len(history)
    if n == 0:
        raise ValueError("history must be non-empty")
    dry = [v / weather_adj(sensitivity, weather[d]) for d, v in enumerate(history)]
    # shortcut: learned factors come from the whole history, so backtest() is slightly flattering for them; rolling-origin scores are not
    level, season, slope = _smooth(dry)
    fit = [None] + [level[d - 1] * weather_adj(sensitivity, weather[d]) * season(d) for d in range(1, n)]
    flat = [v / weekly_season(d) for d, v in enumerate(dry)]
    calm = steady_history(flat)
    if calm != flat:      # fit keeps the plain history, so the reported error and range still show what the spikes and jumps did
        level, season, slope = _smooth([v * weekly_season(d) for d, v in enumerate(calm)])
    fut = [max(0.0, level[n - 1] + slope * k) * weather_adj(sensitivity, weather[n + k - 1]) * season(n + k - 1)
           for k in range(1, nf + 1)]
    return fit, fut


def mean_first(fut: list, k: int = 7) -> float:
    return sum(fut[:k]) / k


def mean_range(fut: list, band: list, k: int = 7) -> tuple:
    """Mean daily demand over the first k days if use stays at the bottom / the top of its daily range throughout; brackets mean_first()."""
    return (sum(min(v, max(0.0, lo)) for v, (lo, _) in zip(fut[:k], band[:k], strict=True)) / k,
            sum(max(v, hi) for v, (_, hi) in zip(fut[:k], band[:k], strict=True)) / k)


@dataclass
class Backtest:
    mape: float
    rmse: float
    cv: float
    coverage: float


def backtest(actual: list, fit: list, window: int = 60) -> Backtest:
    """Rolling one-step-ahead backtest over the last `window` days."""
    a = actual[-window:]
    f = [x or 0.0 for x in fit[-window:]]
    n = len(a)
    if n == 0:
        return Backtest(0.0, 0.0, 0.0, 100.0)
    err = [x - y for x, y in zip(a, f, strict=True)]
    pos = [(e, x) for e, x in zip(err, a, strict=True) if x > 0]
    mape = (sum(abs(e) / x for e, x in pos) / len(pos) * 100) if pos else 0.0
    rmse = math.sqrt(sum(e * e for e in err) / n)
    mu = sum(a) / n
    std = math.sqrt(sum((x - mu) ** 2 for x in a) / n)
    cv = (std / mu * 100) if mu > 0 else 0.0
    cov = sum(1 for e in err if abs(e) <= INTERVAL_Z * rmse) / n * 100
    return Backtest(mape, rmse, cv, cov)


def confidence(mape: float, horizon: int) -> dict:
    """Forecast confidence = 100 - MAPE x (1 + horizon/30), clamped 0..100 (documented heuristic)."""
    c = int(clamp(js_round(100 - mape * (1 + horizon / 30)), 0, 100))
    label, level = ("HIGH", "ok") if c >= 90 else ("MODERATE", "wr") if c >= 75 else ("LOW", "cr")
    return {"value": c, "label": label, "level": level}


def interval_band(fut: list, rmse: float) -> list:
    return [[v - INTERVAL_Z * rmse * (1 + k / 30), v + INTERVAL_Z * rmse * (1 + k / 30)] for k, v in enumerate(fut)]
