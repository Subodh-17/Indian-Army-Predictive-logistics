import { fx } from '../format'
import type { ActionView } from '../recommend'
import type { Allocation, Dashboard, Priority } from '../types'
import { Card } from './ui'

interface Step { name: string; does: string; live: string }

/** Compact end-to-end story: DATA → FORECAST → RISK → PRIORITY → ALLOCATION → ROUTE → DECISION.
 *  Every live value is an existing backend figure (dashboard KPIs, priority queue, allocation, route comparison); nothing is computed here. */
export default function DecisionFlow({ dash, prio, alloc, actions }: { dash: Dashboard | null; prio: Priority[] | null; alloc: Allocation | null; actions: ActionView[] }) {
  const k = dash?.kpis
  const top = prio?.[0]
  const route = actions[0]?.route
  const steps: Step[] = [
    { name: 'DATA', does: 'Scenario consumption, stock, weather, fleet (simulated)', live: dash ? `${fx(dash.data_coverage.historical_records)} records` : '…' },
    { name: 'FORECAST', does: 'Demand per location and supply', live: dash ? `${fx(dash.data_coverage.forward_locations)} bases × ${fx(dash.data_coverage.supply_types)} supplies` : '…' },
    { name: 'RISK', does: 'Days of supply → GREEN / YELLOW / RED', live: k ? `${k.risk_index}/100 · ${k.risk_band}` : '…' },
    { name: 'PRIORITY', does: 'Rank shortages by weighted score', live: top ? `#1 ${top.location} · ${top.supply}` : prio ? 'none at risk' : '…' },
    { name: 'ALLOCATION', does: 'Assign depot stock and vehicles', live: alloc ? `${alloc.rows.filter(r => !r.unmet).length} of ${alloc.rows.length} needs covered in full` : '…' },
    { name: 'ROUTE', does: 'Lowest combined risk / ETA score', live: route ? `${route.id} · ETA ${route.eta_h.toFixed(1)} h` : alloc ? 'see Map screen' : '…' },
    { name: 'DECISION', does: 'Top suggested actions', live: actions.length ? `${actions.length} recommended actions` : '…' },
  ]
  return (
    <Card title="SYSTEM DECISION FLOW · DATA → FORECAST → RISK → PRIORITY → ALLOCATION → ROUTE → DECISION" className="mb-3">
      <ol data-testid="decision-flow" aria-label="System decision flow" className="list-none p-0 m-0 grid grid-cols-2 sm:grid-cols-4 lg:flex lg:items-stretch gap-1.5 lg:gap-0">
        {steps.map((s, i) => {
          const last = i === steps.length - 1
          return (
            <li key={s.name} className="contents lg:flex lg:flex-1 lg:min-w-0 lg:items-stretch">
              <div data-testid={`flow-step-${i + 1}`} className={`bg-ins/80 border px-3 py-2 min-w-0 lg:flex-1 rounded shadow-xs ${last ? 'border-ac' : 'border-ln/70'}`}>
                <span className={`block font-mono text-xs font-semibold tracking-[.14em] uppercase ${last ? 'text-act' : 'text-mu'}`}>{`0${i + 1}`} · {s.name}</span>
                <span className="block text-xs text-soft leading-snug mt-0.5">{s.does}</span>
                <span className="block font-mono text-xs font-medium text-tx mt-1 break-words">{s.live}</span>
              </div>
              {!last && <span aria-hidden className="hidden lg:flex items-center px-1 text-act font-mono text-sm">→</span>}
            </li>
          )
        })}
      </ol>
      <div className="text-xs text-mu mt-2">Rule-based, deterministic pipeline on illustrative scenario data. The last step is a list of suggestions: the app has no approval step and dispatches nothing.</div>
    </Card>
  )
}
