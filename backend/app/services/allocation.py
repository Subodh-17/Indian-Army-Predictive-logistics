"""Decision-support allocation: ranked needs -> feasible routes -> vehicle loads, within real depot stock and vehicle capacity.

First pass: every critical item gets its minimum need before any item gets more. Bases with the fewest open routes go first, because no
other truck can reach them. The minimum need of a critical item is the quantity that leaves 3 days of forecast use once
it arrives, never more than its full need (inventory.minimum_qty).
Second pass: items are topped up to their full need in priority-score order.
In both passes the routes to a base are tried in combined-score order, and the depot ships at most its remaining stock of that supply.
A vehicle serves one route per plan. Vehicles already on the route are filled first; a new one is the smallest that can carry what the
base still needs in this pass, otherwise the largest. Unmet quantity is reported with its binding constraint.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import inventory as inv
from . import routing as rt
from .domain import CRITICAL
from .priority import prioritise


@dataclass
class Leg:
    route: str
    vehicle: str
    depot: str
    quantity: int


@dataclass
class AllocRow:
    prio: object
    need: int
    minimum: int           # minimum need, 0 unless the item is critical
    safety_deficit: int
    routes: list           # feasible routes to the base, best first
    allocated: int = 0
    legs: list = field(default_factory=list)
    unmet_reason: str = ""  # '' | 'VEHICLE CAPACITY' | 'DEPOT STOCK' | 'NO FEASIBLE ROUTE'

    @property
    def unmet(self):
        return self.need - self.allocated

    @property
    def minimum_unmet(self):
        return max(0, self.minimum - self.allocated)

    @property
    def status(self):
        return "FULL" if self.unmet == 0 else "PARTIAL" if self.allocated else "NOT SERVED"


@dataclass
class Allocation:
    rows: list
    used: int
    unmet: int
    capacity_left: int
    depot_stock_after: dict

    def row_for(self, item) -> AllocRow | None:
        """The plan's row for this item, None when it needs nothing."""
        return next((r for r in self.rows if r.prio.item is item), None)


def allocate(result, snap) -> Allocation:
    cap = {vid: c for vid, (_, c) in result.vehicles_eff.items()}
    dstock = dict(snap.depot_stock)
    serves: dict = {}                    # vehicle -> the one route it serves in this plan
    rows = []
    for pr in prioritise(result):
        i = pr.item
        if i.qty <= 0:
            continue
        minimum = inv.minimum_qty(i.dem, i.lead, i.stock, i.qty) if i.status == CRITICAL else 0
        ranked = rt.rank_routes(result.routes, result.vehicles_eff, i.location_id, i.qty)
        rows.append(AllocRow(pr, i.qty, minimum, max(0, int(i.safety - i.stock)), [r["ev"] for r in ranked if r["feasible"]]))

    def load(order, target) -> None:
        for row in order:
            item, reasons = row.prio.item, set()
            for ev in row.routes:
                key = (ev.depot_id, item.supply_id)
                while row.allocated < target(row):
                    avail = dstock.get(key, 0)
                    vs = [v for v, (d, _) in result.vehicles_eff.items() if d == ev.depot_id and int(cap[v]) > 0 and serves.get(v, ev.id) == ev.id]
                    if int(avail) <= 0:
                        reasons.add("DEPOT STOCK")
                        break
                    if not vs:
                        reasons.add("VEHICLE CAPACITY")
                        break
                    q = min(target(row) - row.allocated, avail)
                    loading = [v for v in vs if v in serves]
                    size = q if loading else sum(max(0, target(o) - o.allocated) for o in order if o.prio.item.location_id == item.location_id)
                    vs = loading or vs
                    suff = [v for v in vs if cap[v] >= size]
                    veh = min(suff, key=cap.get) if suff else max(vs, key=cap.get)
                    q = int(min(q, cap[veh]))
                    if q <= 0:
                        reasons.add("DEPOT STOCK" if int(avail) <= 0 else "VEHICLE CAPACITY")
                        break
                    cap[veh] -= q
                    dstock[key] = avail - q
                    row.allocated += q
                    serves[veh] = ev.id
                    leg = next((g for g in row.legs if g.vehicle == veh), None)
                    if leg:
                        leg.quantity += q
                    else:
                        row.legs.append(Leg(ev.id, veh, ev.depot_id, q))
            row.unmet_reason = "" if not row.unmet else "NO FEASIBLE ROUTE" if not row.routes else "DEPOT STOCK" if reasons == {"DEPOT STOCK"} else "VEHICLE CAPACITY"

    load(sorted((r for r in rows if r.minimum), key=lambda r: len(r.routes)), lambda r: r.minimum)
    load(rows, lambda r: r.need)
    return Allocation(rows, sum(r.allocated for r in rows), sum(r.unmet for r in rows), int(sum(cap.values())), dstock)
