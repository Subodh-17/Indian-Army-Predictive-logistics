// Presentation helpers only: they join and phrase data that the backend already computed (priority, allocation, routes).
import { fx } from './format'
import type { Allocation, Priority, Route, Scenario } from './types'

export interface ActionView {
  p: Priority
  need: number
  allocated: number
  unmet: number
  unmetReason: string
  legs: { vehicle: string; route: string; depot: string; quantity: number }[]
  route: Route | null
  headline: string
}

type Leg = { vehicle: string; route: string; depot: string; quantity: number }
/** Legs grouped by depot + route, so a plan that uses two depots is never described as one route: "Depot_A via R03 (V001 + V002: 9,000) and Depot_B via R08 (V005: 4,850)". */
export function legsText(legs: Leg[]): string {
  const g = new Map<string, { depot: string; route: string; vehicles: string[]; qty: number }>()
  for (const l of legs) {
    const k = l.depot + '|' + l.route,
      e = g.get(k) ?? { depot: l.depot, route: l.route, vehicles: [], qty: 0 }
    if (!e.vehicles.includes(l.vehicle)) e.vehicles.push(l.vehicle)
    e.qty += l.quantity
    g.set(k, e)
  }
  return Array.from(g.values())
    .map((e) => `${e.depot} via ${e.route} (${e.vehicles.join(' + ')}: ${fx(e.qty)})`)
    .join(' and ')
}
/** "Depot_A → Base_04 via R03" per depot + route used by a plan (a two-depot plan yields two corridors). */
export function corridorText(legs: Leg[], destination: string): string {
  const seen = new Set<string>(),
    out: string[] = []
  for (const l of legs) {
    const k = l.depot + '|' + l.route
    if (!seen.has(k)) {
      seen.add(k)
      out.push(`${l.depot} → ${destination} via ${l.route}`)
    }
  }
  return out.join(' and ')
}
/** The route carrying the largest share of a plan. */
export const mainRoute = (legs: Leg[]): string | undefined => {
  const q = new Map<string, number>()
  legs.forEach((l) => q.set(l.route, (q.get(l.route) ?? 0) + l.quantity))
  return Array.from(q.entries()).sort((a, b) => b[1] - a[1])[0]?.[0]
}

export function buildActions(prio: Priority[] | null, alloc: Allocation | null, routes: Route[] | null, n = 3): ActionView[] {
  if (!prio || !alloc) return []
  return prio.slice(0, n).map((p) => {
    const row = alloc.rows.find((r) => r.location === p.location && r.supply === p.supply)
    const legs = row?.legs ?? []
    const rid = mainRoute(legs) ?? p.best_route
    const allocated = row?.allocated ?? 0
    const headline = legs.length
      ? `Dispatch ${fx(allocated)} scenario units of ${p.supply} to ${p.location}: ${legsText(legs)}`
      : `No dispatch possible for ${p.supply} at ${p.location} (${(row?.unmet_reason || 'no feasible route').toLowerCase()}). Escalate.`
    return {
      p,
      need: row?.need ?? p.replenish_qty,
      allocated,
      unmet: row?.unmet ?? p.replenish_qty,
      unmetReason: row?.unmet_reason ?? '',
      legs,
      route: routes?.find((r) => r.id === rid) ?? null,
      headline,
    }
  })
}

/** Plain words for the allocator's three reasons. */
export const UNMET_TEXT: Record<string, string> = {
  'VEHICLE CAPACITY': 'every vehicle that can reach it is full or already on another route',
  'DEPOT STOCK': 'the depots that can reach it have no stock left',
  'NO FEASIBLE ROUTE': 'no open route or available vehicle reaches it',
}
/** What could cover the needs the plan leaves short: one part per cause, so no cause hides another. */
export function coverAdvice(s: Scenario, reasons: string[], worse: boolean): string {
  const closed = [...(s.closed_depots ?? []), ...(s.closed_routes ?? [])],
    parts: string[] = []
  if (worse && closed.length) parts.push(`reopen ${closed.join(', ')}`)
  if (s.vehicles < 1 && (reasons.includes('VEHICLE CAPACITY') || !reasons.length))
    parts.push(`restore fleet availability toward 100% (scenario: ${Math.round(s.vehicles * 100)}%)`)
  if (reasons.includes('NO FEASIBLE ROUTE'))
    parts.push(`${parts.length ? '' : 'reopen a route or '}arrange air supply for the bases that no route reaches`)
  if (reasons.includes('DEPOT STOCK')) parts.push('restock the depots that have run out')
  if (reasons.includes('VEHICLE CAPACITY')) parts.push('request surge transport')
  parts.push('defer low-criticality supplies')
  const text = parts.join('; ')
  return text[0].toUpperCase() + text.slice(1) + '.'
}
export const tone = (s: string): 'cr' | 'wr' | 'ok' => (s === 'CRITICAL' ? 'cr' : s === 'WARNING' ? 'wr' : 'ok')
export const FACTOR_LABEL: Record<string, string> = {
  urgency: 'Shortage urgency (days of cover)',
  shortage: 'Shortage volume (unmet share of 14-day demand)',
  deficit: 'Stock deficit vs safety stock',
  criticality: 'Supply criticality',
  lead_time: 'Lead-time pressure',
  route: 'Route feasibility / risk',
  capacity: 'Transport capacity',
}
export const criticalityLabel = (w: number) => (w >= 0.9 ? 'Mission-critical' : w >= 0.7 ? 'High' : w >= 0.5 ? 'Medium' : 'Lower')
