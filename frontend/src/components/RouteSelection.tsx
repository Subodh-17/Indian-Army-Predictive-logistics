import { fx } from '../format'
import type { Route } from '../types'
import { Card, DataTable, LevelTag, Tag } from './ui'

export interface Compare {
  destination: string
  required_units: number
  routes: Route[]
  selected: string | null
  reason: string
  formula: string
  plan_routes?: string[]
}

/** Why the optimiser chose a route: source → destination, the criteria, and a per-alternative "why not". Differences are shown, never recomputed. */
export function whyNot(r: Route, sel: Route | undefined): string {
  if (!sel) return '—'
  if (r.decision === 'NO VEHICLE') return `No available vehicle at ${r.depot}`
  if (r.decision === 'DEPOT OUT OF USE') return `${r.depot} is out of use in this scenario`
  if (r.decision === 'ROUTE CLOSED')
    return r.weather_risk >= 0.85
      ? `Corridor closed: weather risk ${Math.round(r.weather_risk * 100)} is at or above the closure level`
      : 'Corridor closed in this scenario'
  if (r.id === sel.id) return 'Lowest combined score'
  const bits: string[] = []
  const ds = (r.combined_score ?? 0) - (sel.combined_score ?? 0)
  bits.push(`score +${ds.toFixed(2)}`)
  const dr = Math.round((r.risk - sel.risk) * 100),
    de = r.eta_h - sel.eta_h,
    dc = r.vehicle_capacity - sel.vehicle_capacity
  if (dr !== 0) bits.push(`risk ${dr > 0 ? '+' : ''}${dr} pts`)
  if (Math.abs(de) >= 0.05) bits.push(`ETA ${de > 0 ? '+' : ''}${de.toFixed(1)} h`)
  if (dc < 0) bits.push(`capacity ${fx(dc)} scenario units`)
  const tdr = Math.round((r.terrain.risk - sel.terrain.risk) * 100)
  if (tdr > 0) bits.push(`terrain risk +${tdr}`)
  return bits.join(' · ')
}

interface Criterion {
  label: string
  text: (r: Route) => string
  value?: (r: Route) => number
  high?: boolean
}
const CRITERIA: Criterion[] = [
  { label: 'Combined score', text: (r) => r.combined_score?.toFixed(2) ?? '—', value: (r) => r.combined_score ?? Infinity },
  { label: 'Travel time', text: (r) => `${r.eta_h.toFixed(1)} h`, value: (r) => r.eta_h },
  {
    label: 'Route risk',
    text: (r) => `${r.risk_level.toLowerCase()}, ${Math.round(r.risk * 100)}/100`,
    value: (r) => Math.round(r.risk * 100),
  },
  { label: 'Vehicle capacity', text: (r) => `${fx(r.vehicle_capacity)} scenario units`, value: (r) => r.vehicle_capacity, high: true },
  { label: 'Distance', text: (r) => `${fx(r.distance_km)} km`, value: (r) => r.distance_km },
  { label: 'Road', text: (r) => r.road_label.toLowerCase() },
  { label: 'Weather risk', text: (r) => r.weather_level.toLowerCase() },
  { label: 'Terrain risk', text: (r) => `${r.terrain.type}, ${Math.round(r.terrain.risk * 100)}/100` },
  { label: 'Convoy speed', text: (r) => `${r.effective_speed_kmh.toFixed(0)} of ${r.nominal_speed_kmh} km/h` },
]
const blocked = (r: Route) => !r.feasible

/** The route the optimiser picked, its reason, and one table with every candidate side by side. */
export default function RouteSelection({ data, onPick }: { data: Compare; onPick: (r: Route) => void }) {
  const sel = data.routes.find((r) => r.id === data.selected)
  const open = data.routes.filter((r) => !blocked(r))
  // Mark the best value only where at least two open routes differ on it.
  const best = (c: Criterion) => {
    if (!c.value || open.length < 2) return null
    const vs = open.map(c.value),
      b = c.high ? Math.max(...vs) : Math.min(...vs)
    return vs.every((v) => v === b) ? null : b
  }
  return (
    <Card title={`Route to ${data.destination}`}>
      {sel ? (
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 mb-1.5 text-md" data-testid="route-selected">
          <b>{sel.id}</b>
          <span>
            {sel.depot}{' '}
            <span aria-hidden className="text-mu">
              →
            </span>
            <span className="sr-only"> to </span> {sel.destination}
          </span>
          <Tag tone="ok">Best route</Tag>
          <LevelTag level={sel.risk_level} />
        </div>
      ) : (
        <div role="alert" className="text-cr mb-2 font-semibold" data-testid="no-feasible-route">
          {data.reason}
        </div>
      )}
      {sel && (
        <p className="m-0 mb-3 text-sm text-soft" data-testid="route-reason">
          {data.reason}
        </p>
      )}
      {sel && data.plan_routes && (
        <p className="m-0 mb-3 text-sm text-tx" data-testid="route-plan">
          {!data.plan_routes.length
            ? 'The dispatch plan sends nothing to this base.'
            : `The dispatch plan uses ${data.plan_routes.join(' and ')}${
                data.plan_routes.includes(sel.id) ? '.' : ', not by the best route: vehicles and depot stock are shared with other bases.'
              }`}
        </p>
      )}
      <div className="max-md:[&_td]:whitespace-normal max-md:[&_th]:whitespace-normal max-md:[&_td]:px-2 max-md:[&_th]:px-2">
        <DataTable
          compact
          label={`Routes to ${data.destination} compared`}
          head={[
            <span key="m" className="sr-only">
              Measure
            </span>,
            ...data.routes.map((r) => (
              <button
                key={r.id}
                type="button"
                onClick={() => onPick(r)}
                className="bg-transparent border-0 p-0 min-h-[24px] text-sm font-semibold text-tx underline decoration-ln hover:text-act cursor-pointer max-md:min-h-[44px]"
              >
                {r.id} from {r.depot}
              </button>
            )),
          ]}
        >
          <tr>
            <td className="text-mu">Verdict</td>
            {data.routes.map((r) => (
              <td key={r.id}>
                {r.id === data.selected ? (
                  <b className="text-ok">Best route</b>
                ) : r.decision === 'ROUTE CLOSED' ? (
                  <b className="text-cr">Closed</b>
                ) : r.decision === 'DEPOT OUT OF USE' ? (
                  <b className="text-cr">Depot out of use</b>
                ) : r.decision === 'NO VEHICLE' ? (
                  <b className="text-cr">No vehicle</b>
                ) : (
                  'Alternative'
                )}
              </td>
            ))}
          </tr>
          {CRITERIA.map((c) => {
            const b = best(c)
            return (
              <tr key={c.label}>
                <td className="text-mu">{c.label}</td>
                {data.routes.map((r) => {
                  const wins = b !== null && !blocked(r) && c.value?.(r) === b
                  return (
                    <td key={r.id} className={`tabular-nums ${wins ? 'font-semibold text-tx' : 'text-soft'}`}>
                      {c.text(r)}
                      {wins && <span className="text-ok text-xs font-medium"> best</span>}
                    </td>
                  )
                })}
              </tr>
            )
          })}
        </DataTable>
      </div>
      {data.routes
        .filter((r) => r.id !== data.selected)
        .map((r) => (
          <p key={r.id} className="m-0 mt-2 text-sm text-soft">
            <b className="text-tx">Why not {r.id}:</b> {sel || blocked(r) ? whyNot(r, sel ?? r) : 'not selected'}
          </p>
        ))}
      {data.routes.length === 1 && (
        <p className="m-0 mt-2 text-sm text-mu">Only one corridor serves this base, so there is no alternative to compare.</p>
      )}
      <p className="m-0 mt-2 text-xs text-mu">{data.formula}. The lowest score wins.</p>
    </Card>
  )
}
