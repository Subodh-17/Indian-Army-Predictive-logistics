// Presentation rules over figures the API already computed. Nothing here recalculates risk, demand or allocation.
import { blockedText, NO_STOCKOUT, utcDate } from './format'
import type { DashboardSummary, InvItem, Status, SupplyPlan } from './types'

/** Earliest, expected and latest stock-out as label and text; empty for an API release without the range. */
export function stockoutRows(i: InvItem): [string, string][] {
  if (i.days_earliest === undefined || i.days_latest === undefined) return []
  const at = (days: number | null, date: string | null | undefined, none: string) =>
    days === null ? none : `${utcDate(date)} (${days.toFixed(1)} days)`
  const beyond = 'Beyond the 30-day forecast'
  return [
    ['Earliest stock-out', at(i.days_earliest, i.stockout_earliest, beyond)],
    ['Expected stock-out', at(i.days_left, i.stockout_date, NO_STOCKOUT)],
    ['Latest stock-out', at(i.days_latest, i.stockout_latest, beyond)],
  ]
}

/** Which figure the status rests on, and whether the earliest date would be too soon for a resupply that the expected date still allows. */
export function statusReason(i: InvItem): string | null {
  if (i.status_basis === undefined) return null
  const label = i.status === 'CRITICAL' ? 'Critical' : i.status === 'WARNING' ? 'Warning' : 'Normal'
  const why =
    i.status_basis === 'safety_stock'
      ? `${label} because stock is below the safety level, not because of a stock-out date.`
      : i.status_basis === 'expected_date'
      ? `${label} because of the expected date, not the earliest.`
      : 'Normal is judged on the expected date, not the earliest.'
  const lead = i.route_feasible !== false ? i.lead_days : null
  const onlyEarliestIsLate =
    lead !== null && i.days_earliest != null && i.days_earliest < lead && (i.days_left === null || i.days_left >= lead)
  return why + (onlyEarliestIsLate ? ' If use stays at the top of its range, stock runs out before resupply arrives.' : '')
}

/** The positions that run out first: all that share the lowest cover as displayed (one decimal), so no single one is singled out by a hidden digit.
 *  The top-ranked decision is not always among them: priority also weighs criticality, volume and routes. */
export function soonestStockouts(items: InvItem[]): InvItem[] {
  const finite = items.filter((i): i is InvItem & { days_left: number } => i.days_left !== null && Number.isFinite(i.days_left))
  if (!finite.length) return []
  const min = Math.min(...finite.map((i) => i.days_left)).toFixed(1)
  return finite.filter((i) => i.days_left.toFixed(1) === min)
}
const uniq = (xs: string[]) => Array.from(new Set(xs))
export const positionsText = (items: InvItem[]): string =>
  items.length === 1
    ? `${items[0].supply} at ${items[0].location}`
    : `${items.length} supplies at ${list(uniq(items.map((i) => i.location)).sort())}`

/** The forward bases no open route reaches, each with the state of its routes; null when every base can be reached. */
export function cutOffText(d: Pick<DashboardSummary, 'locations' | 'routes'>): string | null {
  const cut = d.locations.filter((l) => l.kind === 'FORWARD' && !d.routes.some((r) => r.destination === l.id && r.feasible))
  if (!cut.length) return null
  const why = (id: string) =>
    d.routes
      .filter((r) => r.destination === id)
      .map((r) => `${r.id} ${blockedText(r)}`)
      .join(', ') || 'no route'
  return `${list(cut.map((l) => `${l.id} (${why(l.id)})`))} ${
    cut.length === 1 ? 'is' : 'are'
  } cut off: no usable route, so nothing can be delivered there.`
}

const list = (xs: string[]) => (xs.length < 2 ? xs.join('') : `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}`)

const DECISION_LIMIT = 20 // the most decisions the API returns; a shorter list holds every need
/** The dispatch plan per supply; rebuilt from the decisions for an API release without `by_supply`, null when that list may be cut off. */
export function supplyPlan(d: Pick<DashboardSummary, 'transport' | 'decisions'>): SupplyPlan[] | null {
  if (d.transport.by_supply) return d.transport.by_supply
  if (d.decisions.length >= DECISION_LIMIT) return null
  const out = new Map<string, SupplyPlan>()
  for (const x of d.decisions) {
    const s = out.get(x.supply) ?? { supply: x.supply, need: 0, allocated: 0, unmet: 0, items: 0, items_full: 0, items_partial: 0 }
    s.need += x.need
    s.allocated += x.allocated
    s.unmet += x.unmet
    s.items++
    if (!x.unmet) s.items_full++
    else if (x.allocated) s.items_partial++
    out.set(x.supply, s)
  }
  return Array.from(out.values()).sort((a, b) => a.supply.localeCompare(b.supply))
}

/** How many needs (one supply at one base) the plan covers in full, in part or not at all. */
export function planCounts(plan: SupplyPlan[]): { needs: number; full: number; partial: number; none: number } {
  const sum = (k: 'items' | 'items_full' | 'items_partial') => plan.reduce((t, s) => t + s[k], 0)
  const needs = sum('items'),
    full = sum('items_full'),
    partial = sum('items_partial')
  return { needs, full, partial, none: needs - full - partial }
}

/** Two or three plain sentences: where the problem is, what runs out first, and what the dispatch plan cannot cover. */
export function situationText(d: Pick<DashboardSummary, 'locations' | 'inventory_matrix' | 'transport' | 'decisions'>): string[] {
  const forward = d.locations.filter((l) => l.kind === 'FORWARD')
  const critical = forward.filter((l) => l.status === 'CRITICAL').map((l) => l.id)
  const first = soonestStockouts(d.inventory_matrix)
  const t = d.transport
  const out = [
    critical.length
      ? `${critical.length} of ${forward.length} forward bases are critical: ${list(critical)}.`
      : `None of the ${forward.length} forward bases is critical.`,
  ]
  if (first.some((i) => i.status !== 'NORMAL') && first[0].days_left !== null)
    out.push(`${positionsText(first)} ${first.length === 1 ? 'runs' : 'run'} out first, in ${first[0].days_left.toFixed(1)} days.`)
  const plan = supplyPlan(d),
    c = plan && planCounts(plan)
  if (c && c.needs > 0) {
    out.push(
      c.full < c.needs
        ? `The plan covers ${c.full} of ${c.needs} supply needs in full and ${c.partial} in part; ${c.none} ${
            c.none === 1 ? 'gets' : 'get'
          } no dispatch.`
        : `The plan covers every supply need in full (${c.needs}).`
    )
  }
  const low = t.critical_below_minimum?.length ?? 0
  if (low) out.push(`${low} critical ${low === 1 ? 'item gets' : 'items get'} less than the minimum; the transport plan says why.`)
  return out
}

export type SortKey = 'location' | 'supply' | 'stock' | 'safety_stock' | 'daily_use' | 'days_left' | 'shortage_14d' | 'status'
const SEVERITY: Record<Status, number> = { CRITICAL: 0, WARNING: 1, NORMAL: 2 }

const coverNum = (d: number | null) => (d === null || !Number.isFinite(d) ? Number.POSITIVE_INFINITY : d)
export function sortInventory(rows: InvItem[], key: SortKey, desc: boolean): InvItem[] {
  const v = (i: InvItem) => (key === 'status' ? SEVERITY[i.status] : key === 'days_left' ? coverNum(i.days_left) : i[key])
  return [...rows].sort((a, b) => {
    const x = v(a),
      y = v(b)
    const c = typeof x === 'number' && typeof y === 'number' ? (x === y ? 0 : x < y ? -1 : 1) : String(x).localeCompare(String(y))
    const tie = coverNum(a.days_left) === coverNum(b.days_left) ? 0 : coverNum(a.days_left) < coverNum(b.days_left) ? -1 : 1
    return (desc ? -c : c) || tie
  })
}

export const countByStatus = (rows: InvItem[]): Record<Status, number> =>
  rows.reduce(
    (n, i) => {
      n[i.status]++
      return n
    },
    { CRITICAL: 0, WARNING: 0, NORMAL: 0 } as Record<Status, number>
  )

/** Width in percent for a bar; anything above zero stays visible. */
export const barPct = (value: number, max: number): number => (max <= 0 || value <= 0 ? 0 : Math.max(2, Math.min(100, (value / max) * 100)))
