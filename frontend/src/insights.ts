// Presentation rules over figures the API already computed. Nothing here recalculates risk, demand or allocation.
import { fx } from './format'
import type { DashboardSummary, InvItem, Status } from './types'

/** The positions that run out first: all that share the lowest cover as displayed (one decimal), so no single one is singled out by a hidden digit.
 *  The top-ranked decision is not always among them: priority also weighs criticality, volume and routes. */
export function soonestStockouts(items: InvItem[]): InvItem[] {
  const finite = items.filter((i): i is InvItem & { days_left: number } => i.days_left !== null && Number.isFinite(i.days_left))
  if (!finite.length) return []
  const min = Math.min(...finite.map(i => i.days_left)).toFixed(1)
  return finite.filter(i => i.days_left.toFixed(1) === min)
}
const uniq = (xs: string[]) => Array.from(new Set(xs))
export const positionsText = (items: InvItem[]): string =>
  items.length === 1 ? `${items[0].supply} at ${items[0].location}` : `${items.length} supplies at ${list(uniq(items.map(i => i.location)).sort())}`

const list = (xs: string[]) => (xs.length < 2 ? xs.join('') : `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}`)

/** Two or three plain sentences: where the problem is, what runs out first, and what the dispatch plan cannot cover. */
export function situationText(d: Pick<DashboardSummary, 'locations' | 'inventory_matrix' | 'transport'>): string[] {
  const forward = d.locations.filter(l => l.kind === 'FORWARD')
  const critical = forward.filter(l => l.status === 'CRITICAL').map(l => l.id)
  const first = soonestStockouts(d.inventory_matrix)
  const t = d.transport
  const out = [critical.length ? `${critical.length} of ${forward.length} forward bases are critical: ${list(critical)}.` : `None of the ${forward.length} forward bases is critical.`]
  if (first.some(i => i.status !== 'NORMAL') && first[0].days_left !== null) out.push(`${positionsText(first)} ${first.length === 1 ? 'runs' : 'run'} out first, in ${first[0].days_left.toFixed(1)} days.`)
  if (t.total_need_units > 0) {
    out.push(t.unmet_units > 0
      ? `Planned dispatches cover ${fx(t.committed_units)} of ${fx(t.total_need_units)} units needed and leave ${fx(t.unmet_units)} unmet.`
      : `Planned dispatches cover all ${fx(t.total_need_units)} units needed.`)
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
    const x = v(a), y = v(b)
    const c = typeof x === 'number' && typeof y === 'number'
      ? (x === y ? 0 : x < y ? -1 : 1)
      : String(x).localeCompare(String(y))
    const tie = coverNum(a.days_left) === coverNum(b.days_left) ? 0 : coverNum(a.days_left) < coverNum(b.days_left) ? -1 : 1
    return (desc ? -c : c) || tie
  })
}

export const countByStatus = (rows: InvItem[]): Record<Status, number> =>
  rows.reduce((n, i) => { n[i.status]++; return n }, { CRITICAL: 0, WARNING: 0, NORMAL: 0 } as Record<Status, number>)

/** Width in percent for a bar; anything above zero stays visible. */
export const barPct = (value: number, max: number): number =>
  max <= 0 || value <= 0 ? 0 : Math.max(2, Math.min(100, (value / max) * 100))
