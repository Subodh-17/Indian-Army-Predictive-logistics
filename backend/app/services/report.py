"""Planning report: one printable HTML file built from the same engine results the screens show."""

from __future__ import annotations

from html import escape

from . import routing as rt
from .domain import NF, T0
from .explain import road_scenario_label, weather_label
from .inventory import by_cover
from .priority import prioritise
from .recommendation import fx
from .simulation import out_before_delivery

CSS = """body{font:14px/1.5 "Segoe UI",Arial,sans-serif;color:#1c2321;max-width:1000px;margin:24px auto;padding:0 16px}
h1{font-size:24px;margin:0 0 4px}h2{font-size:17px;margin:28px 0 8px;border-bottom:2px solid #3d5245;padding-bottom:4px}
.wrap{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:13px}th,td{border:1px solid #b9c2bc;padding:5px 7px;text-align:left;vertical-align:top}th{background:#e8ede9}
td.n{text-align:right;font-variant-numeric:tabular-nums}.note{border-left:4px solid #a86400;background:#fdf4e4;padding:8px 12px}
@media print{body{margin:0;max-width:none}h2{break-after:avoid}tr{break-inside:avoid}}"""


def table(head: list, rows: list) -> str:
    """Numbers are right-aligned; every value is escaped."""
    if not rows:
        return "<p>None.</p>"
    cell = lambda v: (
        f'<td class="n">{escape(fx(v) if isinstance(v, int) else f"{v:,.1f}")}</td>' if isinstance(v, (int, float)) else f"<td>{escape(str(v))}</td>"
    )
    return (
        '<div class="wrap"><table><thead><tr>'
        + "".join(f"<th>{escape(h)}</th>" for h in head)
        + "</tr></thead><tbody>"
        + "".join("<tr>" + "".join(map(cell, r)) + "</tr>" for r in rows)
        + "</tbody></table></div>"
    )


def scenario_lines(p) -> list:
    out = []
    if p.demand:
        out.append(f"Demand +{round(p.demand * 100)}%")
    if p.weather:
        out.append(f"Weather: {weather_label(p.weather)}")
    if p.road:
        out.append(f"Road condition: {road_scenario_label(p.road)}")
    if p.vehicles < 1:
        out.append(f"Vehicle availability {round(p.vehicles * 100)}%")
    if p.closed_routes:
        out.append(f"Closed routes: {', '.join(p.closed_routes)}")
    if p.closed_depots:
        out.append(f"Depots out of use: {', '.join(p.closed_depots)}")
    if p.delay_days:
        out.append(f"Supply delay {p.delay_days:g} days")
    return out or ["Baseline: no disruption"]


def build(res, alloc, sim: dict, vehicles: list, uneven: list, forecast_model: str) -> str:
    p = res.params
    days = lambda i: f"over {NF}" if i.days is None else f"{i.days:.1f}"
    date = lambda i: "not projected" if i.stockout_date is None else i.stockout_date.strftime("%d %b %Y")
    plan = {(r.prio.item.location_id, r.prio.item.supply_id): r for r in alloc.rows}
    at_risk = sorted((i for i in res.items if i.status != "NORMAL"), key=by_cover)
    b, a = sim["before"], sim["after"]
    metrics = [
        ("Critical items", "critical_items"),
        ("Warning items", "warning_items"),
        ("Bases at risk", "shortage_locations"),
        ("Needs not fully covered", "unmet_items"),
        ("Critical items below minimum", "critical_below_minimum"),
        ("Needs that run out before a delivery arrives", "out_before_delivery"),
        ("Mean ETA delay (hours)", "mean_eta_delay_h"),
        ("Overall risk index (0 to 100)", "overall_risk_index"),
    ]
    legs = lambda r: "; ".join(f"{g.vehicle} from {g.depot} by {g.route}: {fx(g.quantity)}" for g in r.legs) or "No delivery possible"
    dry = {id(r) for r in out_before_delivery(alloc)}
    why = lambda r, i: (
        f"{i.status.capitalize()}: {days(i)} days of stock, "
        + (f"{i.lead:.1f} days to resupply" if i.route_feasible else "no usable route")
        + (". Runs out before a delivery can arrive" if id(r) in dry and i.route_feasible else "")
    )
    dispatch = []
    for k, pr in enumerate(prioritise(res), 1):
        r = plan.get((pr.item.location_id, pr.item.supply_id))
        if r:
            dispatch.append(
                [
                    k,
                    pr.item.location_id,
                    pr.item.supply_id,
                    r.need,
                    r.allocated,
                    r.unmet,
                    legs(r) + (f" (short: {r.unmet_reason.lower()})" if r.unmet else ""),
                    why(r, pr.item),
                ]
            )
    routes = [
        [
            r.id,
            r.depot_id,
            r.dest_id,
            "—" if (blk := rt.blocked_reason(r, rt.depot_capacity(res.vehicles_eff, r.depot_id))) else round(r.eta, 1),
            "—" if blk else round(r.risk * 100),
            (blk or "Open").capitalize(),
        ]
        for r in res.routes
    ]
    changed = (
        ""
        if p.is_baseline
        else "<h2>What the disruption changes</h2>"
        + table(["Measure", "Baseline", "This scenario"], [[l, b[k], a[k]] for l, k in metrics])
        + "<ul>"
        + "".join(f"<li>{escape(x)}</li>" for x in sim["explanation"])
        + "</ul>"
    )
    parts = lambda rows: "; ".join(f"{r['location']} {fx(r['quantity'])}" for r in rows)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>Logistics planning report</title><style>{CSS}</style></head><body>
<h1>Logistics planning report</h1><p>Scenario clock: {T0:%d %b %Y %H:%M} UTC</p>
<p class="note">Fictional scenario with simulated data. Decision support only: a person must review and approve any movement.</p>
<h2>Scenario</h2><ul>{"".join(f"<li>{escape(x)}</li>" for x in scenario_lines(p))}</ul>{changed}
<h2>Expected shortages</h2>{table(["Base", "Supply", "Status", "Stock", "Daily use", "Days left", "Expected stock-out", "To replenish"], [[i.location_id, i.supply_id, i.status.capitalize(), round(i.stock), i.dem, days(i), date(i), i.qty] for i in at_risk])}
<h2>Replenishment plan, in priority order</h2>{table(["#", "Base", "Supply", "Need", "Planned", "Short", "Delivery", "Why"], dispatch)}
<h2>Routes</h2>{table(["Route", "Depot", "Base", "ETA (hours)", "Risk (0 to 100)", "State"], routes)}
<h2>Vehicle use in this plan</h2>{table(["Vehicle", "Depot", "Route", "Can carry", "Loaded", "Used"], [[v["vehicle"], v["depot"], v["route"] or "Not used", v["capacity"], v["loaded"], "Unavailable" if v["used_pct"] is None else f"{v['used_pct']}%"] for v in vehicles])}
<h2>Uneven stock between bases</h2>{table(["Supply", "Short at", "Spare at", "Share of shortage the spare stock could cover"], [[u["supply"], parts(u["short"]), parts(u["spare"]), f"{u['coverable_pct']}%"] for u in uneven])}{"<p>The data has no roads between bases, so moving spare stock is an option to examine and is not part of the plan above.</p>" if uneven else ""}
<h2>How the figures were made</h2><ul><li>Demand forecast: {escape(forecast_model)}, adjusted for the scenario. It has not been tested on real demand.</li>
<li>Status comes from fixed rules on days of supply and resupply time. It is not a probability.</li>
<li>The plan is a priority heuristic within depot stock and vehicle capacity. One vehicle serves one route. Another plan could sometimes do better.</li>
<li>Escort, fuel, bridge limits, driver hours and hostile action are not modelled. Stock already on its way is not counted.</li></ul></body></html>"""
