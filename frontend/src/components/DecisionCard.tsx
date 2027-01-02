import { useState } from 'react'
import { fx, NO_STOCKOUT, utcDate } from '../format'
import { barPct } from '../insights'
import { FACTOR_LABEL, legsText, tone, UNMET_TEXT } from '../recommend'
import type { DecisionItem } from '../types'
import { Btn, LevelTag, Meter, StatusTag } from './ui'

/** One ranked decision: what to send where, whether it arrives in time, and how much of the need it covers. Details open in place. */
export function DecisionCard({
  item,
  leadDays,
  routeFeasible = true,
  theoreticalLeadDays,
  selected = false,
  onOpenMap,
  onOpenForecast,
}: {
  item: DecisionItem
  leadDays?: number | null
  routeFeasible?: boolean
  theoreticalLeadDays?: number | null
  selected?: boolean
  onOpenMap: (loc: string, route?: string | null) => void
  onOpenForecast: (loc: string, sup: string) => void
}) {
  const [open, setOpen] = useState(false)
  const why = UNMET_TEXT[item.unmet_reason] ?? item.unmet_reason.toLowerCase()
  const cover = item.days_cover
  const effLead = routeFeasible && leadDays !== undefined && leadDays !== null ? leadDays : null
  const late = cover !== null && effLead !== null && cover < effLead
  const covered = item.need > 0 ? Math.round((item.allocated / item.need) * 100) : 100
  const border = { cr: 'border-l-cr', wr: 'border-l-wrf', ok: 'border-l-ok' }[tone(item.status)]

  return (
    <article
      data-testid={`decision-card-${item.rank}`}
      className={`border border-ln border-l-4 ${border} ${selected ? 'bg-hov' : 'bg-pn'} rounded px-3 py-2.5`}
    >
      <div className="grid gap-x-4 gap-y-2 sm:grid-cols-[minmax(0,1fr)_150px] items-start">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="font-mono text-sm text-mu tabular-nums">{item.rank}</span>
            <h3 className="m-0 text-base font-semibold text-tx">
              {item.supply} · {item.location}
            </h3>
            <StatusTag s={item.status} />
          </div>
          <p className="m-0 mt-1 text-sm text-tx">
            {item.allocated > 0 ? (
              <>
                Send <b>{fx(item.allocated)}</b> of {fx(item.need)} scenario units: {legsText(item.legs)}.
                {item.eta_h !== null && (
                  <>
                    {' '}
                    {item.route_id} takes {item.eta_h.toFixed(1)} h by road.
                  </>
                )}
              </>
            ) : (
              <>
                No dispatch for {fx(item.need)} scenario units{why && <>: {why}</>}. Escalate.
              </>
            )}
          </p>
          {(item.minimum_unmet ?? 0) > 0 && (
            <p className="m-0 mt-0.5 text-xs text-cr font-medium">
              Below the minimum of {fx(item.minimum_need)} scenario units: {fx(item.minimum_unmet)} missing
              {item.allocated > 0 && why && <>, because {why}</>}.
            </p>
          )}
          <p className={`m-0 mt-0.5 text-xs ${late ? 'text-cr font-medium' : 'text-soft'}`}>
            {cover !== null ? (
              <>
                Runs out in {cover.toFixed(1)} d ({utcDate(item.stockout_date)})
              </>
            ) : (
              <>{NO_STOCKOUT}</>
            )}
            {effLead !== null ? (
              <>
                ; resupply takes {effLead.toFixed(1)} d{late && ', which is too late'}
              </>
            ) : !routeFeasible ? (
              <>; no usable route{theoreticalLeadDays != null ? ` (theoretical ETA ${theoreticalLeadDays.toFixed(1)} d)` : ''}</>
            ) : null}
          </p>
        </div>
        <div className="flex sm:flex-col items-center sm:items-stretch gap-3 sm:gap-2">
          <div className="flex-1 sm:flex-none">
            <div className="text-xs text-soft mb-1 tabular-nums">{covered}% of need covered</div>
            <Meter pct={barPct(item.allocated, item.need)} tone={covered >= 100 ? 'ok' : covered > 0 ? 'wr' : 'cr'} />
          </div>
          <Btn
            onClick={() => setOpen((v) => !v)}
            aria-expanded={open}
            aria-label={`${open ? 'Hide' : 'Show'} details for ${item.supply} at ${item.location}`}
            data-testid={`decision-why-${item.rank}`}
            className="text-xs max-md:min-h-[44px]"
          >
            {open ? 'Hide details' : 'Details'}
          </Btn>
        </div>
      </div>

      {open && (
        <div className="mt-2.5 pt-2.5 border-t border-ln text-sm text-soft space-y-2" data-testid={`decision-reason-${item.rank}`}>
          <p className="m-0 text-tx">{item.reason}</p>
          {item.legs.length > 0 && (
            <ul className="m-0 pl-4 list-disc text-xs space-y-0.5">
              {item.legs.map((l) => (
                <li key={l.vehicle + l.route}>
                  {l.vehicle} from {l.depot} via {l.route}: {fx(l.quantity)} scenario units
                </li>
              ))}
            </ul>
          )}
          {item.unmet > 0 && item.allocated > 0 && (
            <p className="m-0 text-xs text-wr">
              {fx(item.unmet)} scenario units stay unmet{why && `: ${why}`}.
            </p>
          )}
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
            <span>
              Priority <b className="font-mono text-tx">{item.score}</b>/100, mostly from:
            </span>
            {Object.entries(item.components)
              .sort((a, b) => b[1] - a[1])
              .slice(0, 3)
              .map(([k, v]) => (
                <span key={k}>
                  {FACTOR_LABEL[k] ?? k} <b className="font-mono text-tx">{Math.round(v * 100)}</b>
                </span>
              ))}
            {item.route_risk_level && (
              <span className="inline-flex items-center gap-1.5">
                Route risk <LevelTag level={item.route_risk_level} />
              </span>
            )}
          </div>
          <div className="flex flex-wrap gap-2">
            <Btn onClick={() => onOpenMap(item.location, item.route_id)} className="text-xs max-md:min-h-[44px]">
              Open on map
            </Btn>
            <Btn onClick={() => onOpenForecast(item.location, item.supply)} className="text-xs max-md:min-h-[44px]">
              Open forecast
            </Btn>
          </div>
        </div>
      )}
    </article>
  )
}
