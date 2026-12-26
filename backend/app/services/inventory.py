"""Inventory calculations: days of supply, shortage prediction, GREEN/YELLOW/RED (NORMAL/WARNING/CRITICAL) risk."""
from __future__ import annotations

import math

from .domain import CRITICAL, NF, OK, WARNING, js_round

# Single source of truth for the risk rules: used by classify()/predicted_shortage() below AND by the /api/inventory/risk-basis explanation.
CRITICAL_MIN_DAYS = 3.0           # cover below this many days is CRITICAL
CRITICAL_LEAD_MARGIN_DAYS = 1.0   # ... or cover below lead time + this margin
WARNING_LEAD_MARGIN_DAYS = 3.0    # cover below lead time + this margin (or stock below safety stock) is WARNING
SHORTAGE_HORIZON_DAYS = 14
MAX_COVER_DAYS = 365               # a stock-out further away than this is not a plannable date: cover counts as unbounded (None)
DEMAND_WINDOW_DAYS = 7            # daily demand = mean of the first 7 forecast days


def days_of_supply(stock: float, daily_demand: float) -> float | None:
    """Days of supply = stock / daily demand. None (unbounded) without demand or beyond MAX_COVER_DAYS."""
    if daily_demand <= 0 or stock > daily_demand * MAX_COVER_DAYS:
        return None
    return stock / daily_demand


def stockout_range(stock: float, low_demand: float, high_demand: float) -> tuple:
    """(earliest, latest) days of supply, from the highest and the lowest daily demand. None beyond the forecast outlook."""
    within = lambda d: None if d is None or d > NF else d
    return within(days_of_supply(stock, high_demand)), within(days_of_supply(stock, low_demand))


def by_cover(item) -> float:
    """Sort key: soonest stock-out first, unbounded cover last."""
    return float("inf") if item.days is None else item.days


def classify(days: float | None, lead_days: float, stock: float, safety: float) -> str:
    """CRITICAL (red): <3 d cover or cover below lead time + 1 d.
    WARNING (yellow): cover below lead time + 3 d, or stock under safety stock. Otherwise NORMAL (green)."""
    if days is not None:
        if days < CRITICAL_MIN_DAYS or days < lead_days + CRITICAL_LEAD_MARGIN_DAYS:
            return CRITICAL
        if days < lead_days + WARNING_LEAD_MARGIN_DAYS:
            return WARNING
    if stock < safety:
        return WARNING
    return OK


def status_basis(status: str, days: float | None, lead_days: float) -> str | None:
    """What raised the status in classify(): the expected stock-out date or stock below the safety level."""
    if status == OK:
        return None
    return "expected_date" if days is not None and (status == CRITICAL or days < lead_days + WARNING_LEAD_MARGIN_DAYS) else "safety_stock"


def predicted_shortage(daily_demand: float, stock: float, horizon_days: int = SHORTAGE_HORIZON_DAYS) -> int:
    """Units short over the horizon: max(0, demand x horizon - stock)."""
    return max(0, js_round(daily_demand * horizon_days - stock))


def replenishment_qty(status: str, safety: float, daily_demand: float, lead_days: float, stock: float) -> int:
    """Quantity to move = safety + 5 days of demand - what is left when the delivery arrives, rounded to 50-unit loads.
    Use that could not happen because the stock had run out is not added to the need."""
    if status == OK:
        return 0
    return max(0, js_round((safety + daily_demand * 5 - max(0, stock - daily_demand * lead_days)) / 50) * 50)


def minimum_qty(daily_demand: float, lead_days: float, stock: float, full_qty: int) -> int:
    """Minimum need of a critical item: the quantity that leaves 3 days of forecast use once it arrives (the
    WARNING cover limit), in 50-unit loads and never more than its full need."""
    return max(0, min(full_qty, math.ceil((daily_demand * WARNING_LEAD_MARGIN_DAYS - max(0, stock - daily_demand * lead_days)) / 50) * 50))


def location_status(n_critical: int, n_warning: int) -> str:
    if n_critical >= 2:
        return CRITICAL
    if n_critical >= 1 or n_warning >= 3:
        return WARNING
    return OK


def overall_risk_index(crit: int, warn: int, n_items: int, avg_route_risk: float, deficit: float, need: float) -> int:
    """0..100 index = 100 x min(1, 2.2 crit/N + 0.8 warn/N + 0.3 route risk + 0.2 capacity-deficit share)."""
    v = 2.2 * crit / n_items + 0.8 * warn / n_items + 0.3 * avg_route_risk + 0.2 * min(1.0, deficit / max(need, 1))
    return js_round(min(100.0, 100 * v))


def risk_band(index: int) -> tuple:
    return ("LOW", "ok") if index < 25 else ("MODERATE", "wr") if index < 45 else ("HIGH", "cr") if index < 65 else ("SEVERE", "cr")


def risk_basis() -> dict:
    """Plain-language source, horizon, rules and limitations of every inventory risk estimate shown by the application."""
    return {
        "method": "deterministic business rules over a demand forecast",
        "source": (
            "Days of supply = current stock / mean daily forecast demand over the next %d days "
            "(null when no stock-out falls within %d days). "
            "Lead time = 1 day + the supply delay of the scenario + the fastest usable corridor's ETA; it is null when no corridor is usable. "
            "Status, quantity and priority then still use the theoretical ETA of the slowest closed or unserved corridor, "
            "so an item can be NORMAL although nothing can reach the location."
            % (DEMAND_WINDOW_DAYS, MAX_COVER_DAYS)
        ),
        "horizon_days": SHORTAGE_HORIZON_DAYS,
        "status_rules": {
            "CRITICAL": f"days of supply < {CRITICAL_MIN_DAYS:g} OR days of supply < lead time + {CRITICAL_LEAD_MARGIN_DAYS:g} day",
            "WARNING": f"days of supply < lead time + {WARNING_LEAD_MARGIN_DAYS:g} days OR stock below safety stock",
            "NORMAL": "none of the above",
        },
        "predicted_shortage": f"max(0, mean daily demand x {SHORTAGE_HORIZON_DAYS} - current stock), in scenario units of that supply",
        "limitations": [
            "These are rule-based indicators, not probabilities: they say nothing about how likely a shortage is.",
            "The thresholds are documented assumptions of this application, not calibrated against real operations.",
            "Only current stock and the consumption forecast are used; transport already under way and supply that is on order are not modelled.",
            f"The earliest and latest stock-out assume that use stays at the top or the bottom of its 80% daily forecast range every day. They are not a probability "
            f"for the date, are not given beyond the {NF}-day forecast, and never change the status, which uses the expected date.",
            "The forecast inherits its own error (see the Demand Forecast page); a more accurate forecast changes these figures.",
        ],
    }
