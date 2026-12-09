import { useState } from 'react'
import { dd, fx } from '../format'
import { FACTOR_LABEL } from '../recommend'
import type { DecisionItem } from '../types'
import { Btn, LevelTag, StatusTag } from './ui'

export function DecisionCard({
  item,
  selected = false,
  onOpenMap,
  onOpenForecast,
}: {
  item: DecisionItem
  selected?: boolean
  onOpenMap: (loc: string, route?: string | null) => void
  onOpenForecast: (loc: string, sup: string) => void
}) {
  const [open, setOpen] = useState(false)
  const corridor = item.depot && item.route_id
    ? `${item.depot} → ${item.location} via ${item.route_id}`
    : `${item.location} (no feasible route)`
  const proposal = item.allocated > 0
    ? `Proposed: dispatch ${fx(item.allocated)} units of ${item.supply} to ${item.location}`
    : `Proposed: escalate transport allocation for ${fx(item.need)} units of ${item.supply} at ${item.location}`
  const legsSummary = item.legs.length
    ? item.legs.map(l => `${l.depot} via ${l.route} (${l.vehicle}: ${fx(l.quantity)} units)`).join('; ')
    : null
  const borderClass = item.status === 'CRITICAL'
    ? 'border-l-cr'
    : item.status === 'WARNING'
      ? 'border-l-wr'
      : 'border-l-ok'

  return (
    <article
      data-testid={`decision-card-${item.rank}`}
      className={`border border-ln border-l-4 ${borderClass} ${selected ? 'bg-hov' : 'bg-pn2/60'} rounded p-3 transition-colors`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-sm font-semibold text-act tabular-nums">#{item.rank}</span>
        <StatusTag s={item.status} />
        <span className="text-xs font-mono text-mu tabular-nums">Priority {item.score}/100</span>
        <span className="ml-auto text-xs font-mono text-soft tabular-nums">
          Stockout in <b className="text-tx">{item.days_cover.toFixed(1)} d</b> ({dd(item.stockout_date)})
        </span>
      </div>

      <h3 className="m-0 mt-1.5 text-base font-semibold text-tx leading-snug">{proposal}</h3>

      <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-soft">
        <span className="font-mono text-xs text-tx">{corridor}</span>
        {item.eta_h !== null && (
          <span className="text-xs font-mono tabular-nums">ETA {item.eta_h.toFixed(1)} h</span>
        )}
        {item.route_risk_level && (
          <span className="inline-flex items-center gap-1 text-xs">
            Route risk: <LevelTag level={item.route_risk_level} />
          </span>
        )}
        {item.unmet > 0 && (
          <span className="text-xs font-medium text-wr">
            Unmet shortfall: {fx(item.unmet)} units{item.unmet_reason ? ` (${item.unmet_reason.toLowerCase()})` : ''}
          </span>
        )}
      </div>

      <div className="mt-2.5 flex flex-wrap items-center gap-2">
        <Btn
          onClick={() => setOpen(v => !v)}
          aria-expanded={open}
          data-testid={`decision-why-${item.rank}`}
          className="text-xs min-h-[32px] px-2.5 py-1"
        >
          {open ? 'Hide why ▴' : 'Why ▾'}
        </Btn>
        <Btn
          onClick={() => onOpenMap(item.location, item.route_id)}
          className="text-xs min-h-[32px] px-2.5 py-1"
        >
          Map →
        </Btn>
        <Btn
          onClick={() => onOpenForecast(item.location, item.supply)}
          className="text-xs min-h-[32px] px-2.5 py-1"
        >
          Forecast →
        </Btn>
      </div>

      {open && (
        <div className="mt-2.5 pt-2.5 border-t border-ln text-xs text-soft space-y-1.5" data-testid={`decision-reason-${item.rank}`}>
          <p className="m-0 text-sm text-tx">{item.reason}</p>
          {legsSummary && (
            <p className="m-0 font-mono text-xs text-soft">Dispatch breakdown: {legsSummary}</p>
          )}
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-mu">
            {Object.entries(item.components)
              .sort((a, b) => b[1] - a[1])
              .slice(0, 4)
              .map(([k, v]) => (
                <span key={k}>
                  {FACTOR_LABEL[k] ?? k}: <b className="font-mono text-tx">{Math.round(v * 100)}</b>
                </span>
              ))}
          </div>
        </div>
      )}
    </article>
  )
}
