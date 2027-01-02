"""Core logistics engine: scenario-aware inventory + route + risk calculation over a Snapshot (port of v3 calc())."""

from __future__ import annotations

from dataclasses import dataclass

from .domain import Params, Snapshot, js_round, day_date
from . import inventory as inv
from .forecasting import weather_adj
from . import routing as rt


@dataclass
class Item:
    location_id: str
    supply_id: str
    sensitivity: float
    criticality: float
    stock: float
    safety: float
    f7: float
    fut: tuple
    hist7: float
    dem: float
    days: float | None
    lead: float
    status: str
    qty: int
    short: int
    stockout_date: object | None
    scale: float
    route_feasible: bool = True
    earliest: float | None = None  # days of supply with use at the top of its range; None beyond the forecast outlook
    latest: float | None = None


@dataclass
class LocStatus:
    id: str
    status: str
    n_critical: int
    n_warning: int
    n_normal: int
    min_days: float | None
    min_supply: str | None
    short: int
    dem: float
    route_feasible: bool = True


@dataclass
class Result:
    params: Params
    weather: float
    weather_now: float
    items: list
    locs: list
    routes: list  # list[RouteEval]
    vehicles_eff: dict  # {vehicle_id: (depot_id, effective_capacity)}
    capacity: int
    need: int
    deficit: int
    n_critical: int
    n_warning: int
    avg_route_risk: float
    risk_index: int
    short_total: int
    mean_delay: float
    avg_days: float | None
    shortage_locations: int
    unbounded_items: int = 0

    def route(self, rid):
        return next(r for r in self.routes if r.id == rid)

    def routes_to(self, dest):
        return [r for r in self.routes if r.dest_id == dest]


def weather_now(snapshot: Snapshot) -> float:
    """Weather index on the routes: the mean of the measured ones, or the scenario's simulated index where nothing was measured."""
    on_routes = [r.weather for r in snapshot.routes]
    if on_routes and None not in on_routes:
        return sum(on_routes) / len(on_routes)
    w, nd = snapshot.weather, snapshot.nd
    return (w[nd] + w[nd + 1] + w[nd + 2]) / 3


def weather_scale(snapshot: Snapshot, fut: tuple, sensitivity: float, severity: float, days: int = 7) -> float:
    """How much worse weather raises the next week's demand. The forecast already includes each day's outlook, so only the step from
    that day's weather to the scenario's is added; no day is pushed above 0.9 or made milder."""
    if not severity:
        return 1.0
    now = snapshot.weather[snapshot.nd : snapshot.nd + days]
    horizon = min(len(fut), len(now), days)
    if horizon == 0:
        return 1.0
    base = sum(fut[:horizon])
    worse = sum(
        f * weather_adj(sensitivity, w + severity * max(0.0, 0.9 - w)) / weather_adj(sensitivity, w) for f, w in zip(fut[:horizon], now[:horizon], strict=True)
    )
    return worse / base if base > 0 else 1.0


def compute(snap: Snapshot, p: Params) -> Result:
    wn = weather_now(snap)
    worse = lambda index: index + p.weather * max(0.0, 0.9 - index)  # noqa: E731
    w = worse(wn)

    routes = [rt.evaluate_route(r, worse(wn if r.weather is None else r.weather), p) for r in snap.routes]
    veff = {v.id: (v.depot_id, js_round(v.capacity * p.vehicles) if v.available and v.depot_id not in p.closed_depots else 0) for v in snap.vehicles}
    cap = sum(c for _, c in veff.values())

    lead = {}
    loc_feasible = {}
    for loc in snap.forward:
        dest_routes = [r for r in routes if r.dest_id == loc.id]
        open_etas = [r.eta for r in dest_routes if not rt.blocked_reason(r, rt.depot_capacity(veff, r.depot_id))]
        all_etas = [r.eta for r in dest_routes]
        loc_feasible[loc.id] = bool(open_etas)
        # A base without a usable route keeps its slowest one, so that closing one more route never makes its stock look safer.
        eta = min(open_etas) if open_etas else max(all_etas, default=0)
        lead[loc.id] = 1 + p.delay_days + eta / 24

    items = []
    for ps in snap.positions:
        s = snap.supply(ps.supply_id)
        scale = (1 + p.demand) * weather_scale(snap, ps.fut, s.sensitivity, p.weather)
        dem = ps.f7 * scale
        days = inv.days_of_supply(ps.stock, dem)
        earliest, latest = inv.stockout_range(ps.stock, *(d * scale for d in ps.f7_range))
        ld = lead[ps.location_id]
        feas = loc_feasible[ps.location_id]
        st = inv.classify(days, ld, ps.stock, ps.safety_stock)
        items.append(
            Item(
                ps.location_id,
                ps.supply_id,
                s.sensitivity,
                s.criticality,
                ps.stock,
                ps.safety_stock,
                ps.f7,
                ps.fut,
                ps.hist7,
                dem,
                days,
                ld,
                st,
                inv.replenishment_qty(st, ps.safety_stock, dem, ld, ps.stock),
                inv.predicted_shortage(dem, ps.stock, 14),
                day_date(snap.nd + days) if days is not None else None,
                scale,
                route_feasible=feas,
                earliest=earliest,
                latest=latest,
            )
        )

    locs = []
    for loc in snap.forward:
        it = [i for i in items if i.location_id == loc.id]
        c = sum(1 for i in it if i.status == "CRITICAL")
        n = sum(1 for i in it if i.status == "WARNING")
        finite_it = [i for i in it if i.days is not None]
        if finite_it:
            mn = min(finite_it, key=lambda i: i.days)
            min_days, min_supply = mn.days, mn.supply_id
        else:
            min_days, min_supply = None, None
        locs.append(
            LocStatus(
                loc.id,
                inv.location_status(c, n),
                c,
                n,
                len(it) - c - n,
                min_days,
                min_supply,
                sum(i.short for i in it),
                sum(i.dem for i in it),
                route_feasible=loc_feasible[loc.id],
            )
        )

    need = sum(i.qty for i in items)
    deficit = max(0, need - cap)
    N = len(items)
    crit = sum(1 for i in items if i.status == "CRITICAL")
    warn = sum(1 for i in items if i.status == "WARNING")
    ar = sum(r.risk for r in routes) / len(routes)
    # For the index a route that cannot be used counts as full risk, and the needs of a base without any route as not carried.
    index_risk = sum(1.0 if rt.blocked_reason(r, rt.depot_capacity(veff, r.depot_id)) else r.risk for r in routes) / len(routes)
    cut_off = sum(i.qty for i in items if not i.route_feasible)
    risk = inv.overall_risk_index(crit, warn, N, index_risk, max(deficit, cut_off), need)
    finite_days = [i.days for i in items if i.days is not None]
    avg_days = (sum(finite_days) / len(finite_days)) if finite_days else None
    return Result(
        p,
        w,
        wn,
        items,
        locs,
        routes,
        veff,
        cap,
        need,
        deficit,
        crit,
        warn,
        ar,
        risk,
        sum(i.short for i in items),
        sum(r.delay for r in routes) / len(routes),
        avg_days,
        sum(1 for l in locs if l.status != "NORMAL"),
        unbounded_items=N - len(finite_days),
    )
