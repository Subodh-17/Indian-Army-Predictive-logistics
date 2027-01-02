import type { ReactNode } from 'react'
import { formatCover, fx, NO_STOCKOUT, utcDate } from '../format'
import { useApp } from '../state'
import { legsText } from '../recommend'
import type { Insight, Why } from '../types'
import { Btn, KV, StatusTag, Table, Tag, Why as WhyBox } from './ui'

export function InsightPanel({ i, showCompare = false }: { i: Insight | null; showCompare?: boolean }) {
  const { pick } = useApp()
  if (!i) return <div className="text-md">No actionable shortages under current conditions.</div>
  return (
    <div>
      <div className="mb-1.5">
        <Tag>Rule-based</Tag> <span className="text-xs text-mu">Worked out by fixed rules, not by a learned model</span>
      </div>
      <div className="text-md mb-2">{i.headline}</div>
      <KV
        rows={[
          ['Location', i.location],
          ['Supply', i.supply],
          ['Predicted demand (14 d)', `${fx(i.predicted_demand_14d)} scenario units`],
          ['Current stock', `${fx(i.stock)} scenario units`],
          ['Safety stock', `${fx(i.safety_stock)} scenario units`],
          [
            'Runs out in',
            i.days_cover === null ? (
              <span className="text-mu">{NO_STOCKOUT}</span>
            ) : (
              <span className="text-cr">
                {i.days_cover.toFixed(1)} days · {utcDate(i.stockout_date)}
              </span>
            ),
          ],
          ['Needed', `${fx(i.replenish_qty)} scenario units`],
          ...(i.legs
            ? [
                [
                  'Dispatch plan sends',
                  i.legs.length ? (
                    `${fx(i.allocated)} of ${fx(i.replenish_qty)}: ${legsText(i.legs)}`
                  ) : (
                    <span className="text-cr">Nothing</span>
                  ),
                ] as [string, ReactNode],
              ]
            : []),
        ]}
      />
      <WhyBox>
        <b>Reason:</b> {i.reason}
      </WhyBox>
      {showCompare && (
        <div className="mt-2">
          <Btn onClick={() => pick('loc', i.location)}>View route comparison</Btn>
        </div>
      )}
    </div>
  )
}

export function WhyAtRisk({ why }: { why: Why }) {
  return (
    <div className="mb-3">
      <div className="mb-2">
        <b>{why.location}</b> <StatusTag s={why.status} />{' '}
        <span className="text-mu text-sm ml-1">
          weather index {why.weather_index.toFixed(2)} ·{' '}
          {why.best_route ? `best route ${why.best_route}: ${why.best_route_risk_level} (${why.best_route_risk}/100)` : 'no usable route'}
        </span>
      </div>
      <Table head={['Supply', 'Demand change', 'Stock', 'Cover', 'Safety stock', 'Lead time']}>
        {why.items.map((x) => (
          <tr key={x.supply}>
            <td>{x.supply}</td>
            <td className={x.demand_change_pct > 0 ? 'text-cr' : 'text-ok'}>
              {x.demand_change_pct > 0 ? '+' : ''}
              {x.demand_change_pct.toFixed(0)}%
            </td>
            <td>{fx(x.stock)}</td>
            <td>{formatCover(x.days_cover)} d</td>
            <td>
              {fx(x.safety)}
              {x.below_safety ? ' ▼' : ''}
            </td>
            <td>
              {x.route_feasible !== false && x.lead_days !== null ? (
                `${x.lead_days.toFixed(1)} d`
              ) : (
                <span className="text-cr text-xs">
                  No usable route{x.theoretical_lead_days != null ? ` (${x.theoretical_lead_days.toFixed(1)} d in theory)` : ''}
                </span>
              )}
            </td>
          </tr>
        ))}
      </Table>
      <WhyBox>{why.summary}</WhyBox>
    </div>
  )
}
