import { formatCover, fx, NO_STOCKOUT, riskColor, utcDate } from '../format'
import { useApp } from '../state'
import type { Allocation, Container, Insight, Priority, Why } from '../types'
import { Btn, Card, KV, Kpi, KpiGrid, Note, StatusTag, Table, Tag, Why as WhyBox, act } from './ui'

export function InsightPanel({ i, showCompare = false }: { i: Insight | null; showCompare?: boolean }) {
  const { pick } = useApp()
  if (!i) return <div className="text-md">No actionable shortages under current conditions.</div>
  return (
    <div>
      <div className="mb-1.5"><Tag>RULE-BASED ENGINE</Tag> <span className="text-xs text-mu">not machine learning · not an LLM</span></div>
      <div className="text-md mb-2">{i.headline}</div>
      <KV rows={[['Location', i.location], ['Supply', i.supply], ['Predicted demand (14 d)', `${fx(i.predicted_demand_14d)} units`], ['Current stock', `${fx(i.stock)} units`],
        ['Safety stock', `${fx(i.safety_stock)} units`], ['Runs out in', i.days_cover === null ? <span className="text-mu">{NO_STOCKOUT}</span> : <span className="text-cr">{i.days_cover.toFixed(1)} days · {utcDate(i.stockout_date)}</span>],
        ['Recommended replenishment', `${fx(i.replenish_qty)} units`], ['Source / Vehicle / Route', i.source ? `${i.source} · ${i.vehicle} · ${i.route}` : '—']]} />
      <WhyBox><b>Reason:</b> {i.reason}</WhyBox>
      {showCompare && <div className="mt-2"><Btn onClick={() => pick('loc', i.location)}>VIEW ROUTE COMPARISON →</Btn></div>}
    </div>
  )
}

export function WhyAtRisk({ why }: { why: Why }) {
  return (
    <div className="mb-3">
      <div className="mb-2"><b>{why.location}</b> <StatusTag s={why.status} /> <span className="font-mono text-mu text-sm ml-1">weather index {why.weather_index.toFixed(2)} · {why.best_route ? `best route ${why.best_route}: ${why.best_route_risk_level} (${why.best_route_risk}/100)` : 'no usable route'}</span></div>
      <Table head={['SUPPLY', 'DEMAND Δ', 'STOCK', 'COVER', 'SAFETY', 'LEAD TIME']}>
        {why.items.map(x => (
          <tr key={x.supply}><td>{x.supply}</td><td className={x.demand_change_pct > 0 ? 'text-cr' : 'text-ok'}>{x.demand_change_pct > 0 ? '+' : ''}{x.demand_change_pct.toFixed(0)}%</td>
            <td>{fx(x.stock)}</td><td>{formatCover(x.days_cover)} d</td><td>{fx(x.safety)}{x.below_safety ? ' ▼' : ''}</td><td>{x.route_feasible !== false && x.lead_days !== null ? `${x.lead_days.toFixed(1)} d` : <span className="text-cr text-xs">No usable route{x.theoretical_lead_days != null ? ` (${x.theoretical_lead_days.toFixed(1)} d in theory)` : ''}</span>}</td></tr>
        ))}
      </Table>
      <WhyBox>{why.summary}</WhyBox>
    </div>
  )
}

export function PriorityQueue({ rows }: { rows: Priority[] }) {
  const { pick } = useApp()
  return (
    <Card title="SUPPLY PRIORITY QUEUE · DECISION-SUPPORT PRIORITY SCORE">
      <Table head={['RANK', 'LOCATION', 'SUPPLY', 'RISK', 'PRIORITY SCORE', 'SHORTAGE HORIZON', 'BEST ROUTE', 'REPLEN.']}>
        {rows.slice(0, 10).map(p => (
          <tr key={p.location + p.supply} className="row" {...act(() => pick('loc', p.location))}>
            <td className="font-mono font-semibold">#{p.rank}</td>
            <td>{p.location}</td>
            <td className="font-medium text-tx">{p.supply}</td>
            <td><StatusTag s={p.status} /></td>
            <td>
              <div className="flex items-center gap-2">
                <span className="font-mono font-bold">{p.score}</span>
                <div className="h-1.5 bg-bar w-16 rounded-full overflow-hidden">
                  <i className="block h-full bg-ac rounded-full" style={{ width: p.score + '%' }} />
                </div>
              </div>
            </td>
            <td>{p.days_cover === null ? '>365 d' : `${p.days_cover.toFixed(1)} d · ${utcDate(p.stockout_date)}`}</td>
            <td>{p.route_feasible && p.best_route ? <span className="font-mono text-act">{p.best_route}</span> : <span className="text-cr font-mono text-xs">NO USABLE ROUTE</span>}</td>
            <td className="tabular-nums font-semibold">{fx(p.replenish_qty)}</td>
          </tr>
        ))}
        {!rows.length && <tr><td colSpan={8}>No at-risk items.</td></tr>}
      </Table>
      <Note>Showing {Math.min(10, rows.length)} of {rows.length} at-risk items. Score (0–100) = 100 × (0.30 shortage urgency + 0.15 shortage volume + 0.15 stock deficit + 0.15 supply criticality + 0.10 lead-time pressure + 0.10 route feasibility/risk + 0.05 transport capacity). Weights are fixed, documented assumptions of this system.</Note>
    </Card>
  )
}

export function AllocationPanel({ a }: { a: Allocation }) {
  const { pick } = useApp()
  const reasons = Object.entries(a.unmet_by_reason)
  return (
    <Card title="ALLOCATION PLAN">
      <div className="flex items-center gap-2 mb-3">
        <span className="w-1.5 h-1.5 rounded-full bg-ac" />
        <span className="font-mono text-act text-xs uppercase tracking-wide">{a.label}</span>
      </div>
      <KpiGrid>
        <Kpi label="TOTAL NEED" value={fx(a.total_need)} sub="units" /><Kpi label="FLEET CAPACITY" value={fx(a.fleet_capacity)} sub="units" />
        <Kpi label="ALLOCATED" value={fx(a.allocated)} sub="units" tone="ok" /><Kpi label="UNMET" value={fx(a.unmet)} sub={reasons.map(([k, v]) => `${k.toLowerCase()}: ${fx(v)}`).join(' · ') || 'units'} tone={a.unmet ? 'cr' : 'ok'} />
        <Kpi label="CAPACITY LEFT" value={fx(a.capacity_left)} sub="units" />
      </KpiGrid>
      <Table head={['RANK', 'LOCATION', 'SUPPLY', 'SCORE', 'SAFETY DEFICIT', 'LEAD TIME', 'NEED', 'ALLOCATED', 'UNMET', 'DISPATCH (VEHICLE VIA ROUTE)', 'STATUS']}>
        {a.rows.map(o => (
          <tr key={o.location + o.supply} className="row" {...act(() => pick('loc', o.location))}>
            <td className="font-mono font-semibold">#{o.rank}</td>
            <td>{o.location}</td>
            <td className="font-medium text-tx">{o.supply}</td>
            <td className="font-mono">{o.score}</td>
            <td className="tabular-nums">{fx(o.safety_deficit)}</td>
            <td className="tabular-nums">{o.route_feasible !== false && o.lead_days !== null ? `${o.lead_days.toFixed(1)} d` : <span className="text-cr text-xs">No usable route</span>}</td>
            <td className="tabular-nums">{fx(o.need)}</td>
            <td className="tabular-nums font-semibold text-ok">{fx(o.allocated)}</td>
            <td className={`tabular-nums ${o.unmet ? 'text-cr font-semibold' : 'text-mu'}`}>{fx(o.unmet)}</td>
            <td className="font-mono text-xs">{o.legs.map(g => `${g.vehicle} via ${g.route}: ${fx(g.quantity)}`).join('; ') || '—'}</td>
            <td>{o.unmet === 0 ? <Tag tone="ok">FULL</Tag> : o.allocated ? <Tag tone="wr">PARTIAL</Tag> : <Tag tone="cr">NOT SERVED</Tag>}</td>
          </tr>
        ))}
        {!a.rows.length && <tr><td colSpan={11}>No allocation required.</td></tr>}
      </Table>
      <Note>
        <span>Order = priority score. NEED = safety-stock deficit + predicted demand over lead time + 5-day buffer. Routes are tried in combined-score order, only if the depot has an available vehicle; each shipment is limited by the depot's actual stock of that supply and loaded within effective vehicle capacity (smallest sufficient vehicle first).</span>
        {a.notes.map(n => <span key={n}>{n}</span>)}
      </Note>
    </Card>
  )
}

export function IotFeed({ containers, notice }: { containers: Container[]; notice: string }) {
  return (
    <Card title="SIMULATED IoT INVENTORY FEED · SIMULATED SENSOR DATA">
      <div className="border border-wr/50 bg-warnbg text-wr px-3 py-1.5 rounded text-sm mb-3 flex items-center gap-2">
        <span className="w-1.5 h-1.5 rounded-full bg-wr" />
        <span>{notice}</span>
      </div>
      <Table head={['CONTAINER ID', 'SOURCE', 'DESTINATION', 'SUPPLY', 'QUANTITY', 'STATUS', 'SIMULATED LAST UPDATE']}>
        {containers.map(c => (
          <tr key={c.container_id}>
            <td className="font-mono text-act">{c.container_id}</td>
            <td>{c.source}</td>
            <td>{c.destination}</td>
            <td className="font-medium text-tx">{c.supply}</td>
            <td className="tabular-nums font-semibold">{fx(c.quantity)}</td>
            <td><Tag>{c.status}</Tag></td>
            <td className="font-mono text-xs text-mu">{c.last_update_sim.slice(11, 16)}Z (sim)</td>
          </tr>
        ))}
        {!containers.length && <tr><td colSpan={7}>No containers in the feed.</td></tr>}
      </Table>
      <Note>Simulated sensor data only. Container IDs, statuses and timestamps are generated from the allocation plan and the simulation clock.</Note>
    </Card>
  )
}

export const riskStyle = (r: number) => ({ color: riskColor(r) })
