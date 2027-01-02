"""Uneven stock: supplies that run short at one base while another base holds more than it needs."""

from __future__ import annotations

from .domain import OK

LOAD = 50  # quantities move in 50-unit loads, as in inventory.replenishment_qty


def spare_qty(i) -> int:
    """Stock above the base's own replenishment target (safety stock + use over the resupply time + 5 days). Only a base in NORMAL state can spare any,
    and a base that no route reaches keeps everything, because nothing can replace it."""
    if i.status != OK or not i.route_feasible:
        return 0
    return max(0, int((i.stock - i.safety - i.dem * (i.lead + 5)) // LOAD) * LOAD)


def uneven_stock(result) -> list:
    """Per supply with both a shortage and a spare quantity, largest coverable share of the shortage first."""
    out = []
    for supply in dict.fromkeys(i.supply_id for i in result.items):
        items = [i for i in result.items if i.supply_id == supply]
        short = [
            {"location": i.location_id, "status": i.status, "quantity": i.qty, "days_left": None if i.days is None else round(i.days, 2)}
            for i in items
            if i.qty > 0
        ]
        spare = [
            {"location": i.location_id, "quantity": sq, "days_left": None if i.days is None else round(i.days, 2)} for i in items if (sq := spare_qty(i)) > 0
        ]
        if short and spare:
            need, extra = sum(s["quantity"] for s in short), sum(s["quantity"] for s in spare)
            out.append(
                {
                    "supply": supply,
                    "short": short,
                    "spare": sorted(spare, key=lambda s: -s["quantity"]),
                    "need": need,
                    "spare_total": extra,
                    "coverable": min(need, extra),
                    "coverable_pct": round(100 * min(need, extra) / need),
                }
            )
    return sorted(out, key=lambda r: -r["coverable_pct"])
