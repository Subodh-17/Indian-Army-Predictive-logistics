import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { ApiError, get, post, useApi, useCatalog } from '../api'
import IotFlow, { type FlowState } from '../components/IotFlow'
import { useApp } from '../state'
import { useAuth } from '../auth'
import { usePalette } from '../theme'
import { Async, Btn, act, Card, ConfirmDialog, DataTable, ErrorBox, GridHalf, PageHeader, SearchInput, StatusTag, Tag, useToast } from '../components/ui'
import { LineChartBox } from '../components/Charts'
import { fx } from '../format'
import type { InvItem, IotEvent, Status } from '../types'

interface Proj { days: number[]; projected_stock: number[]; safety_stock: number; days_left: number }
interface IotResult {
  event_id?: number; stock_before: number; stock_after: number; clipped_at_zero: boolean
  item: { days_left: number; status: string } | null; location_status: string | null
  dashboard: { critical_items: number; warning_items: number; risk_index: number }; notice: string
  request?: { event_type: string; location_id: string; supply_id: string; quantity: number }
}

export default function Inventory() {
  const pal = usePalette()
  const { route, navigate, sq, refreshKey, refresh } = useApp()
  const { locs: LOCS, sups: SUPS } = useCatalog(refreshKey)
  const [f, setF] = useState({ l: route.loc ?? '', t: route.sup ?? '', s: route.status ?? '' })
  const [searchText, setSearchText] = useState('')
  const [selKey, setSelKey] = useState<string | null>(null)
  const [flow, setFlow] = useState<FlowState | null>(null)

  useEffect(() => {
    setF({ l: route.loc ?? '', t: route.sup ?? '', s: route.status ?? '' })
  }, [route.loc, route.sup, route.status])

  function updateFilters(next: { l: string; t: string; s: string }) {
    setF(next)
    navigate(
      { view: 'inv', loc: next.l || undefined, sup: next.t || undefined, status: (next.s || undefined) as Status | undefined },
      { replace: true, preserveScroll: true },
    )
  }

  const inv = useApi<InvItem[]>(
    '/api/inventory' + (sq ? sq + '&' : '?') + new URLSearchParams({ ...(f.l && { location: f.l }), ...(f.t && { supply: f.t }), ...(f.s && { risk: f.s }) }).toString(),
    refreshKey,
  )
  const q = searchText.trim().toLowerCase()
  const rows = (inv.data ?? []).filter(i => !q || i.location.toLowerCase().includes(q) || i.supply.toLowerCase().includes(q) || i.status.toLowerCase().includes(q))
  const cur = rows.find(i => i.location + i.supply === selKey) ?? rows[0]
  const proj = useApi<Proj>(cur ? '/api/inventory/projection' + (sq ? sq + '&' : '?') + new URLSearchParams({ location: cur.location, supply: cur.supply }).toString() : null, refreshKey)
  const events = useApi<IotEvent[]>('/api/iot/events?limit=8', refreshKey)

  return (
    <div>
      <PageHeader title="Inventory" subtitle="Stock positions against safety threshold, 14-day projections, and simulated RFID / ESP32 stock events." />

      <div className="panel px-3.5 py-2.5 mb-3 flex flex-wrap gap-3 items-center">
        <div className="flex items-center gap-1.5">
          <label className="text-mu font-mono text-xs uppercase tracking-wide" htmlFor="il">Location</label>
          <select id="il" value={f.l} onChange={e => updateFilters({ ...f, l: e.target.value })}>
            <option value="">All</option>
            {LOCS.map(x => <option key={x}>{x}</option>)}
          </select>
        </div>
        <div className="flex items-center gap-1.5">
          <label className="text-mu font-mono text-xs uppercase tracking-wide" htmlFor="it">Supply</label>
          <select id="it" value={f.t} onChange={e => updateFilters({ ...f, t: e.target.value })}>
            <option value="">All</option>
            {SUPS.map(x => <option key={x}>{x}</option>)}
          </select>
        </div>
        <div className="flex items-center gap-1.5">
          <label className="text-mu font-mono text-xs uppercase tracking-wide" htmlFor="is">Risk</label>
          <select id="is" value={f.s} onChange={e => updateFilters({ ...f, s: e.target.value })}>
            <option value="">All</option>
            {['CRITICAL', 'WARNING', 'NORMAL'].map(x => <option key={x}>{x}</option>)}
          </select>
        </div>
        <SearchInput value={searchText} onChange={setSearchText} placeholder="Filter text (/)" className="w-44" />
        <span className="font-mono text-xs ml-auto bg-ins px-2.5 py-1 border border-ln rounded" data-testid="item-count">{rows.length} items</span>
      </div>

      {cur && (
        <Card title={`Stock projection · ${cur.location} · ${cur.supply} · 14 d`} className="mb-3">
          <Async state={proj} what="projection">
            {p => (
              <LineChartBox
                xFormat={s => s}
                height={220}
                data={p.days.map((d, i) => ({ date: 'D+' + d, stock: p.projected_stock[i], safety: p.safety_stock })) as never}
                lines={[{ key: 'stock', name: 'Projected stock', color: pal.accent }, { key: 'safety', name: 'Safety stock', color: pal.danger, dashed: true }]}
              />
            )}
          </Async>
        </Card>
      )}

      <RiskBasis refreshKey={refreshKey} />

      <Card title="Inventory position" className="mb-3">
        <Async state={inv} what="inventory">
          {() => (
            <>
              <div className="hidden md:block">
                <DataTable stickyFirstCol label="Inventory position" head={['Location', 'Supply', 'Stock', 'Safety', 'Daily use', 'Days left', 'Pred. shortage 14 d', 'Risk']}>
                  {rows.map(i => (
                    <tr key={i.location + i.supply} className={`row ${cur && cur.location + cur.supply === i.location + i.supply ? 'sel' : ''}`} {...act(() => setSelKey(i.location + i.supply))}>
                      <td className="font-mono font-semibold">{i.location}</td>
                      <td>{i.supply}</td>
                      <td className="font-mono tabular-nums">{fx(i.stock)}</td>
                      <td className="font-mono tabular-nums">{fx(i.safety_stock)}</td>
                      <td className="font-mono tabular-nums">{fx(i.daily_use)}</td>
                      <td className="font-mono tabular-nums">{i.days_left.toFixed(1)}</td>
                      <td className="font-mono tabular-nums">{fx(i.shortage_14d)}</td>
                      <td><StatusTag s={i.status} /></td>
                    </tr>
                  ))}
                  {!rows.length && <tr><td colSpan={8}>No items match filters.</td></tr>}
                </DataTable>
              </div>
              <div className="md:hidden space-y-2">
                {rows.map(i => (
                  <button
                    key={i.location + i.supply}
                    type="button"
                    onClick={() => setSelKey(i.location + i.supply)}
                    className={`w-full text-left border rounded p-2.5 cursor-pointer ${cur && cur.location + cur.supply === i.location + i.supply ? 'border-ac bg-ins' : 'border-ln bg-pn'}`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono font-semibold text-base text-tx">{i.location} · {i.supply}</span>
                      <StatusTag s={i.status} />
                    </div>
                    <div className="text-xs text-mu font-mono mt-1">
                      Stock {fx(i.stock)} / Safety {fx(i.safety_stock)} · {i.days_left.toFixed(1)} d left · Short {fx(i.shortage_14d)}
                    </div>
                  </button>
                ))}
                {!rows.length && <div className="text-sm text-mu">No items match filters.</div>}
              </div>
            </>
          )}
        </Async>
      </Card>

      <IotFlow state={flow} />

      <GridHalf>
        <IotControls onDone={refresh} onFlow={setFlow} locs={LOCS} sups={SUPS} />
        <Card title="Recent simulated RFID / ESP32 events · PostgreSQL iot_events">
          <Async state={events} what="IoT events">
            {ev => (
              <DataTable compact label="Recent simulated telemetry events" head={['ID', 'Device', 'Type', 'Location', 'Supply', 'Qty', 'Stock']}>
                {ev.map(e => (
                  <tr key={e.id}>
                    <td className="font-mono">{e.id}</td>
                    <td className="font-mono">{e.device_id}</td>
                    <td>{e.event_type}</td>
                    <td className="font-mono">{e.location_id}</td>
                    <td>{e.supply_id}</td>
                    <td className="font-mono tabular-nums">{fx(e.quantity)}</td>
                    <td className="font-mono tabular-nums">{fx(e.stock_before)} → {fx(e.stock_after)}</td>
                  </tr>
                ))}
                {!ev.length && <tr><td colSpan={7}>No events yet. Send one on the left.</td></tr>}
              </DataTable>
            )}
          </Async>
          <div className="text-xs text-mu mt-2"><Tag tone="wr">SIMULATED</Tag> Events come from a software simulator, not hardware.</div>
        </Card>
      </GridHalf>
    </div>
  )
}

interface Basis {
  method: string; source: string; horizon_days: number; status_rules: Record<string, string>; predicted_shortage: string; limitations: string[]
  forecast_model: { model_id: string; family: string; fallback_reason: string | null }
  shortage_onset_model: { integrated_with_inventory_status: boolean; reason: string; required_inputs: Record<string, string>; available_in_application: Record<string, boolean> }
}

function RiskBasis({ refreshKey }: { refreshKey?: number }) {
  const b = useApi<Basis>('/api/inventory/risk-basis', refreshKey)
  return (
    <details className="panel p-3.5 mb-3" data-testid="risk-basis">
      <summary className="cursor-pointer font-mono text-xs tracking-[.1em] font-semibold text-mu hover:text-tx select-none uppercase">
        How is this risk estimated? · Source, horizon, limitations
      </summary>
      <Async state={b} what="risk method">
        {x => (
          <div className="mt-3 text-sm space-y-2 border-t border-ln pt-3">
            <p><b>Method:</b> {x.method}. {x.source}</p>
            <p><b>Forecast used:</b> <span className="font-mono text-act">{x.forecast_model.model_id}</span> ({x.forecast_model.family.replace('_', ' ')}){x.forecast_model.fallback_reason ? ` — ${x.forecast_model.fallback_reason}` : ''}.</p>
            <p><b>Horizon:</b> {x.horizon_days} days. Predicted shortage = {x.predicted_shortage}.</p>
            <ul className="list-disc pl-5 space-y-0.5">{Object.entries(x.status_rules).map(([k, v]) => <li key={k}><b>{k}:</b> {v}</li>)}</ul>
            <div><b>Limitations:</b><ul className="list-disc pl-5 space-y-0.5">{x.limitations.map(l => <li key={l}>{l}</li>)}</ul></div>
            <p data-testid="shortage-model-status"><b>Trained shortage-onset model:</b> {x.shortage_onset_model.integrated_with_inventory_status ? 'Used for status.' : 'Not used for these statuses.'} {x.shortage_onset_model.reason}</p>
          </div>
        )}
      </Async>
    </details>
  )
}

function IotControls({ onDone, onFlow, locs: LOCS, sups: SUPS }: { onDone: () => void; onFlow: (s: FlowState | null) => void; locs: string[]; sups: string[] }) {
  const { can } = useAuth()
  const { push } = useToast()
  const [v, setV] = useState({ event_type: 'RECEIVE', location_id: 'Base_04', supply_id: 'Medical', quantity: 2000 })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<ApiError | null>(null)
  const [out, setOut] = useState<IotResult[] | null>(null)
  const [confirmReset, setConfirmReset] = useState(false)
  const closeReset = useCallback(() => setConfirmReset(false), [])

  async function run(fn: () => Promise<IotResult[]>, opts?: { item?: { l: string; s: string }; reset?: boolean; req?: NonNullable<IotResult['request']> & { device_id?: string; tag_id?: string }; toast?: string }) {
    setBusy(true); setErr(null)
    try {
      let before: FlowState['before']
      if (!opts?.reset) {
        try {
          const d = await get<{ kpis: { critical_shortages: number; risk_index: number } }>('/api/dashboard')
          before = { critical: Number(d.kpis.critical_shortages), risk: Number(d.kpis.risk_index) }
          if (opts?.item) {
            const it = await get<InvItem[]>(`/api/inventory?location=${opts.item.l}&supply=${opts.item.s}`)
            if (it[0]) { before.itemStatus = it[0].status; before.itemDays = it[0].days_left }
          }
        } catch { before = undefined }
      }
      const res = await fn()
      setOut(res)
      onFlow(opts?.reset ? null : { events: res.map(o => ({ ...o, request: o.request ?? opts?.req })), before })
      onDone()
      if (opts?.toast) push(opts.toast, 'ok')
    } catch (e) {
      setErr(e instanceof ApiError ? e : new ApiError(0, 'UNKNOWN', String(e)))
    } finally {
      setBusy(false)
    }
  }

  const send = (e: FormEvent) => {
    e.preventDefault()
    const body = { device_id: 'ESP32-SIM-01', tag_id: 'RFID-SIM-' + Math.floor(1000 + Math.random() * 9000), ...v, quantity: Number(v.quantity), note: 'manual simulated scan' }
    void run(async () => [await post<IotResult>('/api/iot/update', body)], {
      item: { l: v.location_id, s: v.supply_id },
      req: { event_type: body.event_type, location_id: body.location_id, supply_id: body.supply_id, quantity: body.quantity, device_id: body.device_id, tag_id: body.tag_id },
      toast: `${body.event_type} ${body.location_id} · ${body.supply_id} recorded`,
    })
  }

  if (!can('operator')) {
    return (
      <Card title="Simulated ESP32 / RFID scanner">
        <p role="note" data-testid="iot-readonly">Recording inventory events requires the operator role. You have read-only access; the events recorded so far are listed alongside.</p>
      </Card>
    )
  }

  return (
    <Card title="Simulated ESP32 / RFID scanner">
      <form onSubmit={send} className="flex flex-wrap gap-2 items-end mb-3">
        <label className="text-xs text-mu">Event<br /><select value={v.event_type} onChange={e => setV({ ...v, event_type: e.target.value })}>{['RECEIVE', 'ISSUE', 'COUNT'].map(x => <option key={x}>{x}</option>)}</select></label>
        <label className="text-xs text-mu">Location<br /><select value={v.location_id} onChange={e => setV({ ...v, location_id: e.target.value })}>{LOCS.map(x => <option key={x}>{x}</option>)}</select></label>
        <label className="text-xs text-mu">Supply<br /><select value={v.supply_id} onChange={e => setV({ ...v, supply_id: e.target.value })}>{SUPS.map(x => <option key={x}>{x}</option>)}</select></label>
        <label className="text-xs text-mu">Quantity<br /><input type="number" min={0} step={10} className="w-24" value={v.quantity} onChange={e => setV({ ...v, quantity: Number(e.target.value) })} /></label>
        <Btn type="submit" primary disabled={busy}>SEND SCAN</Btn>
        <Btn disabled={busy} onClick={() => void run(async () => (await post<{ events: IotResult[] }>('/api/iot/simulate', { count: 5 })).events, { toast: 'Executed 5 simulated telemetry events' })}>RUN SIMULATOR ×5</Btn>
        {can('admin') && <Btn disabled={busy} onClick={() => setConfirmReset(true)} data-testid="reset-inventory">RESET INVENTORY</Btn>}
      </form>

      {confirmReset && (
        <ConfirmDialog
          title="Reset all inventory?"
          phrase="RESET"
          confirmLabel="RESET INVENTORY"
          busy={busy}
          onCancel={closeReset}
          onConfirm={() => { setConfirmReset(false); void run(async () => { await post('/api/iot/reset'); return [] }, { reset: true, toast: 'Inventory restored to seeded scenario state' }) }}
          consequence={<>Every stock level returns to its scenario starting value and <b>all recorded IoT and RFID events are deleted</b>. Alerts, priorities and allocations are recalculated. This cannot be undone. The reset is written to the audit log under your name.</>}
        />
      )}

      {err && <ErrorBox error={err} />}
      {out && out.length > 0 && (
        <div role="status" data-testid="iot-result" className="text-sm">
          {out.map((o, i) => (
            <div key={i} className="mb-1.5 border-l-[3px] border-ac pl-2 bg-ins py-1">
              {o.request && <b>{o.request.event_type} {o.request.location_id}/{o.request.supply_id} ×{fx(o.request.quantity)} · </b>}
              stock {fx(o.stock_before)} → <b>{fx(o.stock_after)}</b>{o.clipped_at_zero ? ' (clipped at 0)' : ''}
              {o.item && <> · cover {o.item.days_left.toFixed(1)} d · {o.item.status}</>} · dashboard: {o.dashboard.critical_items} critical, risk {o.dashboard.risk_index}/100
            </div>
          ))}
          <div className="text-mu text-xs">{out[0].notice}</div>
        </div>
      )}
      {out && out.length === 0 && !err && <div className="text-ok text-sm">Inventory restored to the seeded state.</div>}
      <div className="text-xs text-mu mt-2">Each scan goes browser → FastAPI → PostgreSQL (iot_events + inventory), refreshing alerts, priority and allocation.</div>
    </Card>
  )
}
