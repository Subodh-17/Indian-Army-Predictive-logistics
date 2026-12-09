import { useCallback, useState, type FormEvent } from 'react'
import { ApiError, get, post, useApi, useCatalog } from '../api'
import IotFlow, { type FlowState } from '../components/IotFlow'
import { useApp } from '../state'
import { useAuth } from '../auth'
import { usePalette } from '../theme'
import { Async, Btn, act, Card, ConfirmDialog, ErrorBox, GridHalf, PageTitle, StatusTag, Table, Tag } from '../components/ui'
import { LineChartBox } from '../components/Charts'
import { fx } from '../format'
import type { InvItem, IotEvent } from '../types'

interface Proj { days: number[]; projected_stock: number[]; safety_stock: number; days_left: number }
interface IotResult { event_id?: number; stock_before: number; stock_after: number; clipped_at_zero: boolean; item: { days_left: number; status: string } | null; location_status: string | null; dashboard: { critical_items: number; warning_items: number; risk_index: number }; notice: string; request?: { event_type: string; location_id: string; supply_id: string; quantity: number } }

export default function Inventory() {
  const pal = usePalette()
  const { sq, refreshKey, refresh } = useApp()
  const { locs: LOCS, sups: SUPS } = useCatalog(refreshKey)
  const [f, setF] = useState({ l: '', t: '', s: '' })
  const [selKey, setSelKey] = useState<string | null>(null)
  const [flow, setFlow] = useState<FlowState | null>(null)
  const inv = useApi<InvItem[]>('/api/inventory' + (sq ? sq + '&' : '?') + new URLSearchParams({ ...(f.l && { location: f.l }), ...(f.t && { supply: f.t }), ...(f.s && { risk: f.s }) }).toString(), refreshKey)
  const rows = inv.data ?? []
  const cur = rows.find(i => i.location + i.supply === selKey) ?? rows[0]
  const proj = useApi<Proj>(cur ? '/api/inventory/projection' + (sq ? sq + '&' : '?') + new URLSearchParams({ location: cur.location, supply: cur.supply }).toString() : null, refreshKey)
  const events = useApi<IotEvent[]>('/api/iot/events?limit=8', refreshKey)
  return (
    <div>
      <PageTitle>INVENTORY · SUPPLY RISK</PageTitle>
      <div className="bento-card px-3.5 py-2.5 mb-3 flex flex-wrap gap-3 items-center">
        <div className="flex items-center gap-1.5">
          <label className="text-mu font-mono text-[11px] uppercase tracking-wide" htmlFor="il">LOCATION</label>
          <select id="il" value={f.l} onChange={e => setF({ ...f, l: e.target.value })}><option value="">All</option>{LOCS.map(x => <option key={x}>{x}</option>)}</select>
        </div>
        <div className="flex items-center gap-1.5">
          <label className="text-mu font-mono text-[11px] uppercase tracking-wide" htmlFor="it">SUPPLY</label>
          <select id="it" value={f.t} onChange={e => setF({ ...f, t: e.target.value })}><option value="">All</option>{SUPS.map(x => <option key={x}>{x}</option>)}</select>
        </div>
        <div className="flex items-center gap-1.5">
          <label className="text-mu font-mono text-[11px] uppercase tracking-wide" htmlFor="is">RISK</label>
          <select id="is" value={f.s} onChange={e => setF({ ...f, s: e.target.value })}><option value="">All</option>{['CRITICAL', 'WARNING', 'NORMAL'].map(x => <option key={x}>{x}</option>)}</select>
        </div>
        <span className="font-mono text-[11px] ml-auto bg-ins px-2.5 py-1 border border-ln/70 rounded-sm" data-testid="item-count">{rows.length} items</span>
      </div>
      {cur && <Card title={`STOCK PROJECTION · ${cur.location} · ${cur.supply} · 14 D`} className="mb-3">
        <Async state={proj} what="projection">{p => (
          <LineChartBox xFormat={s => s} height={220} data={p.days.map((d, i) => ({ date: 'D+' + d, stock: p.projected_stock[i], safety: p.safety_stock })) as never}
            lines={[{ key: 'stock', name: 'Projected stock', color: pal.accent }, { key: 'safety', name: 'Safety stock', color: pal.danger, dashed: true }]} />)}</Async>
      </Card>}
      <RiskBasis refreshKey={refreshKey} />
      <Card title="INVENTORY POSITION" className="mb-3">
        <Async state={inv} what="inventory">{() => (
          <Table head={['LOCATION', 'SUPPLY', 'STOCK', 'SAFETY', 'DAILY USE', 'DAYS LEFT', 'PRED. SHORTAGE 14 D', 'RISK']}>
            {rows.map(i => (
              <tr key={i.location + i.supply} className={`row ${cur && cur.location + cur.supply === i.location + i.supply ? 'sel' : ''}`} {...act(() => setSelKey(i.location + i.supply))}>
                <td>{i.location}</td><td>{i.supply}</td><td>{fx(i.stock)}</td><td>{fx(i.safety_stock)}</td><td>{fx(i.daily_use)}</td><td>{i.days_left.toFixed(1)}</td><td>{fx(i.shortage_14d)}</td><td><StatusTag s={i.status} /></td></tr>))}
            {!rows.length && <tr><td colSpan={8}>No items match filters.</td></tr>}
          </Table>)}</Async>
      </Card>
      <IotFlow state={flow} />
      <GridHalf>
        <IotControls onDone={refresh} onFlow={setFlow} locs={LOCS} sups={SUPS} />
        <Card title="RECENT SIMULATED RFID / ESP32 EVENTS · POSTGRESQL iot_events">
          <Async state={events} what="IoT events">{ev => (
            <Table head={['ID', 'DEVICE', 'TYPE', 'LOCATION', 'SUPPLY', 'QTY', 'STOCK']}>
              {ev.map(e => <tr key={e.id}><td>{e.id}</td><td className="font-mono">{e.device_id}</td><td>{e.event_type}</td><td>{e.location_id}</td><td>{e.supply_id}</td><td>{fx(e.quantity)}</td><td>{fx(e.stock_before)} → {fx(e.stock_after)}</td></tr>)}
              {!ev.length && <tr><td colSpan={7}>No events yet. Send one on the left.</td></tr>}
            </Table>)}</Async>
          <div className="text-[11px] text-mu mt-2"><Tag tone="wr">SIMULATED</Tag> Events come from a software simulator, not hardware.</div>
        </Card>
      </GridHalf>
    </div>
  )
}

interface Basis { method: string; source: string; horizon_days: number; status_rules: Record<string, string>; predicted_shortage: string; limitations: string[]
  forecast_model: { model_id: string; family: string; fallback_reason: string | null }
  shortage_onset_model: { integrated_with_inventory_status: boolean; reason: string; required_inputs: Record<string, string>; available_in_application: Record<string, boolean> } }

/** Source, horizon, rules and limitations of every risk figure on this page (from /api/inventory/risk-basis). */
function RiskBasis({ refreshKey }: { refreshKey?: number }) {
  const b = useApi<Basis>('/api/inventory/risk-basis', refreshKey)
  return (
    <details className="bento-card p-3.5 mb-3" data-testid="risk-basis">
      <summary className="cursor-pointer font-mono text-[11px] tracking-[.12em] font-semibold text-mu hover:text-tx transition-colors select-none">
        HOW IS THIS RISK ESTIMATED? · SOURCE, HORIZON, LIMITATIONS
      </summary>
      <Async state={b} what="risk method">{x => (
        <div className="mt-3 text-[12.5px] space-y-2 border-t border-ln/60 pt-3">
          <p><b>Method:</b> {x.method}. {x.source}</p>
          <p><b>Forecast used:</b> <span className="font-mono text-act">{x.forecast_model.model_id}</span> ({x.forecast_model.family.replace('_', ' ')}){x.forecast_model.fallback_reason ? ` — ${x.forecast_model.fallback_reason}` : ''}.</p>
          <p><b>Horizon:</b> {x.horizon_days} days. Predicted shortage = {x.predicted_shortage}.</p>
          <ul className="list-disc pl-5 space-y-0.5">{Object.entries(x.status_rules).map(([k, v]) => <li key={k}><b>{k}:</b> {v}</li>)}</ul>
          <div><b>Limitations:</b><ul className="list-disc pl-5 space-y-0.5">{x.limitations.map(l => <li key={l}>{l}</li>)}</ul></div>
          <p data-testid="shortage-model-status"><b>Trained shortage-onset model:</b> {x.shortage_onset_model.integrated_with_inventory_status ? 'Used for status.' : 'Not used for these statuses.'} {x.shortage_onset_model.reason}</p>
        </div>)}</Async>
    </details>
  )
}

function IotControls({ onDone, onFlow, locs: LOCS, sups: SUPS }: { onDone: () => void; onFlow: (s: FlowState | null) => void; locs: string[]; sups: string[] }) {
  const { can } = useAuth()
  const [v, setV] = useState({ event_type: 'RECEIVE', location_id: 'Base_04', supply_id: 'Medical', quantity: 2000 })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<ApiError | null>(null)
  const [out, setOut] = useState<IotResult[] | null>(null)
  const [confirmReset, setConfirmReset] = useState(false)
  const closeReset = useCallback(() => setConfirmReset(false), [])
  async function run(fn: () => Promise<IotResult[]>, opts?: { item?: { l: string; s: string }; reset?: boolean; req?: NonNullable<IotResult['request']> & { device_id?: string; tag_id?: string } }) {
    setBusy(true); setErr(null)
    try {
      let before: FlowState['before']
      if (!opts?.reset) {                    // context for the Telemetry -> Database -> Impact view; failure here must never block the scan
        try {
          const d = await get<{ kpis: { critical_shortages: number; risk_index: number } }>('/api/dashboard')
          before = { critical: Number(d.kpis.critical_shortages), risk: Number(d.kpis.risk_index) }
          if (opts?.item) { const it = await get<InvItem[]>(`/api/inventory?location=${opts.item.l}&supply=${opts.item.s}`); if (it[0]) { before.itemStatus = it[0].status; before.itemDays = it[0].days_left } }
        } catch { before = undefined }
      }
      const res = await fn(); setOut(res)
      onFlow(opts?.reset ? null : { events: res.map(o => ({ ...o, request: o.request ?? opts?.req })), before }); onDone() } catch (e) { setErr(e instanceof ApiError ? e : new ApiError(0, 'UNKNOWN', String(e))) } finally { setBusy(false) }
  }
  const send = (e: FormEvent) => {
    e.preventDefault()
    const body = { device_id: 'ESP32-SIM-01', tag_id: 'RFID-SIM-' + Math.floor(1000 + Math.random() * 9000), ...v, quantity: Number(v.quantity), note: 'manual simulated scan' }
    run(async () => [await post<IotResult>('/api/iot/update', body)], { item: { l: v.location_id, s: v.supply_id }, req: { event_type: body.event_type, location_id: body.location_id, supply_id: body.supply_id, quantity: body.quantity, device_id: body.device_id, tag_id: body.tag_id } })
  }
  if (!can('operator')) return (
    <Card title="SIMULATED ESP32 / RFID SCANNER">
      <p role="note" data-testid="iot-readonly">Recording inventory events requires the operator role. You have read-only access; the events recorded so far are listed alongside.</p>
    </Card>)
  return (
    <Card title="SIMULATED ESP32 / RFID SCANNER">
      <form onSubmit={send} className="flex flex-wrap gap-2 items-end mb-3">
        <label className="text-[11px] text-mu">EVENT<br /><select value={v.event_type} onChange={e => setV({ ...v, event_type: e.target.value })}>{['RECEIVE', 'ISSUE', 'COUNT'].map(x => <option key={x}>{x}</option>)}</select></label>
        <label className="text-[11px] text-mu">LOCATION<br /><select value={v.location_id} onChange={e => setV({ ...v, location_id: e.target.value })}>{LOCS.map(x => <option key={x}>{x}</option>)}</select></label>
        <label className="text-[11px] text-mu">SUPPLY<br /><select value={v.supply_id} onChange={e => setV({ ...v, supply_id: e.target.value })}>{SUPS.map(x => <option key={x}>{x}</option>)}</select></label>
        <label className="text-[11px] text-mu">QUANTITY<br /><input type="number" min={0} step={10} className="w-24" value={v.quantity} onChange={e => setV({ ...v, quantity: Number(e.target.value) })} /></label>
        <Btn type="submit" primary disabled={busy}>SEND SCAN</Btn>
        <Btn disabled={busy} onClick={() => run(async () => (await post<{ events: IotResult[] }>('/api/iot/simulate', { count: 5 })).events)}>RUN SIMULATOR ×5</Btn>
        {can('admin') && <Btn disabled={busy} onClick={() => setConfirmReset(true)} data-testid="reset-inventory">RESET INVENTORY</Btn>}
      </form>
      {confirmReset && (
        <ConfirmDialog title="Reset all inventory?" phrase="RESET" confirmLabel="RESET INVENTORY" busy={busy} onCancel={closeReset}
          onConfirm={() => { setConfirmReset(false); run(async () => { await post('/api/iot/reset'); return [] }, { reset: true }) }}
          consequence={<>Every stock level returns to its scenario starting value and <b>all recorded IoT and RFID events are deleted</b>. Alerts, priorities and allocations are recalculated. This cannot be undone. The reset is written to the audit log under your name.</>} />
      )}
      {err && <ErrorBox error={err} />}
      {out && out.length > 0 && (
        <div role="status" data-testid="iot-result" className="text-[12px]">
          {out.map((o, i) => (
            <div key={i} className="mb-1.5 border-l-[3px] border-ac pl-2 bg-ins py-1">
              {o.request && <b>{o.request.event_type} {o.request.location_id}/{o.request.supply_id} ×{fx(o.request.quantity)} · </b>}
              stock {fx(o.stock_before)} → <b>{fx(o.stock_after)}</b>{o.clipped_at_zero ? ' (clipped at 0)' : ''}
              {o.item && <> · cover {o.item.days_left.toFixed(1)} d · {o.item.status}</>} · dashboard: {o.dashboard.critical_items} critical, risk {o.dashboard.risk_index}/100
            </div>))}
          <div className="text-mu text-[11px]">{out[0].notice}</div>
        </div>)}
      {out && out.length === 0 && !err && <div className="text-ok text-[12px]">Inventory restored to the seeded state.</div>}
      <div className="text-[11px] text-mu mt-2">Each scan goes browser → FastAPI → PostgreSQL (iot_events + inventory), then alerts, priority and allocation tables are refreshed. All telemetry is simulated.</div>
    </Card>
  )
}
