import { useCallback, useState, type FormEvent } from 'react'
import { ApiError, get, post } from '../api'
import { type FlowState } from './IotFlow'
import { useAuth } from '../auth'
import { Btn, Card, ConfirmDialog, ErrorBox, useToast } from './ui'
import { formatCover, fx } from '../format'
import type { InvItem } from '../types'

interface IotResult {
  event_id?: number
  stock_before: number
  stock_after: number
  clipped_at_zero: boolean
  item: { days_left: number | null; status: string } | null
  location_status: string | null
  dashboard: { critical_items: number; warning_items: number; risk_index: number }
  notice: string
  request?: { event_type: string; location_id: string; supply_id: string; quantity: number }
}

export default function IotControls({
  onDone,
  onFlow,
  locs: LOCS,
  sups: SUPS,
}: {
  onDone: () => void
  onFlow: (s: FlowState | null) => void
  locs: string[]
  sups: string[]
}) {
  const { can } = useAuth()
  const { push } = useToast()
  const [v, setV] = useState({ event_type: 'RECEIVE', location_id: 'Base_04', supply_id: 'Medical', quantity: 2000 })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<ApiError | null>(null)
  const [out, setOut] = useState<IotResult[] | null>(null)
  const [confirmReset, setConfirmReset] = useState(false)
  const closeReset = useCallback(() => setConfirmReset(false), [])

  async function run(
    fn: () => Promise<IotResult[]>,
    opts?: {
      item?: { l: string; s: string }
      reset?: boolean
      req?: NonNullable<IotResult['request']> & { device_id?: string; tag_id?: string }
      toast?: string
    }
  ) {
    setBusy(true)
    setErr(null)
    try {
      let before: FlowState['before']
      if (!opts?.reset) {
        try {
          const d = await get<{ kpis: { critical_shortages: number; risk_index: number } }>('/api/dashboard')
          before = { critical: Number(d.kpis.critical_shortages), risk: Number(d.kpis.risk_index) }
          if (opts?.item) {
            const it = await get<InvItem[]>(`/api/inventory?location=${opts.item.l}&supply=${opts.item.s}`)
            if (it[0]) {
              before.itemStatus = it[0].status
              before.itemDays = it[0].days_left ?? undefined
            }
          }
        } catch {
          before = undefined
        }
      }
      const res = await fn()
      setOut(res)
      onFlow(opts?.reset ? null : { events: res.map((o) => ({ ...o, request: o.request ?? opts?.req })), before })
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
    const body = {
      device_id: 'ESP32-SIM-01',
      tag_id: 'RFID-SIM-' + Math.floor(1000 + Math.random() * 9000),
      ...v,
      quantity: Number(v.quantity),
      note: 'manual simulated scan',
    }
    void run(async () => [await post<IotResult>('/api/iot/update', body)], {
      item: { l: v.location_id, s: v.supply_id },
      req: {
        event_type: body.event_type,
        location_id: body.location_id,
        supply_id: body.supply_id,
        quantity: body.quantity,
        device_id: body.device_id,
        tag_id: body.tag_id,
      },
      toast: `${body.event_type} ${body.location_id} · ${body.supply_id} recorded`,
    })
  }

  if (!can('operator')) {
    return (
      <Card title="Simulated ESP32 / RFID scanner">
        <p role="note" data-testid="iot-readonly">
          Recording inventory events requires the operator role. You have read-only access; the events recorded so far are listed alongside.
        </p>
      </Card>
    )
  }

  return (
    <Card title="Simulated ESP32 / RFID scanner">
      <form onSubmit={send} className="flex flex-wrap gap-2 items-end mb-3">
        <label className="text-xs text-mu">
          Event
          <br />
          <select value={v.event_type} onChange={(e) => setV({ ...v, event_type: e.target.value })}>
            {['RECEIVE', 'ISSUE', 'COUNT'].map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
        </label>
        <label className="text-xs text-mu">
          Location
          <br />
          <select value={v.location_id} onChange={(e) => setV({ ...v, location_id: e.target.value })}>
            {LOCS.map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
        </label>
        <label className="text-xs text-mu">
          Supply
          <br />
          <select value={v.supply_id} onChange={(e) => setV({ ...v, supply_id: e.target.value })}>
            {SUPS.map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
        </label>
        <label className="text-xs text-mu">
          Quantity
          <br />
          <input
            type="number"
            min={0}
            step={10}
            className="w-24"
            value={v.quantity}
            onChange={(e) => setV({ ...v, quantity: Number(e.target.value) })}
          />
        </label>
        <Btn type="submit" primary disabled={busy}>
          Send scan
        </Btn>
        <Btn
          disabled={busy}
          onClick={() =>
            void run(async () => (await post<{ events: IotResult[] }>('/api/iot/simulate', { count: 5 })).events, {
              toast: 'Executed 5 simulated telemetry events',
            })
          }
        >
          Simulate 5 scans
        </Btn>
        {can('admin') && (
          <Btn disabled={busy} onClick={() => setConfirmReset(true)} data-testid="reset-inventory">
            Reset inventory
          </Btn>
        )}
      </form>

      {confirmReset && (
        <ConfirmDialog
          title="Reset all inventory?"
          phrase="RESET"
          confirmLabel={busy ? 'Resetting…' : 'Reset inventory'}
          busy={busy}
          onCancel={closeReset}
          onConfirm={() =>
            void run(
              async () => {
                await post('/api/iot/reset')
                return []
              },
              { reset: true, toast: 'Inventory restored to seeded scenario state' }
            ).finally(closeReset)
          }
          consequence={
            <>
              Every stock level returns to its scenario starting value and <b>all recorded IoT and RFID events are deleted</b>. Alerts,
              priorities and allocations are recalculated. This cannot be undone. The reset is written to the audit log under your name.
            </>
          }
        />
      )}

      {err && <ErrorBox error={err} />}
      {out && out.length > 0 && (
        <div role="status" data-testid="iot-result" className="text-sm">
          {out.map((o, i) => (
            <div key={i} className="mb-1.5 border-l-[3px] border-ac pl-2 bg-ins py-1">
              {o.request && (
                <b>
                  {o.request.event_type} {o.request.location_id}/{o.request.supply_id} ×{fx(o.request.quantity)} ·{' '}
                </b>
              )}
              stock {fx(o.stock_before)} → <b>{fx(o.stock_after)}</b>
              {o.clipped_at_zero ? ' (clipped at 0)' : ''}
              {o.item && (
                <>
                  {' '}
                  · cover {formatCover(o.item.days_left)} d · {o.item.status}
                </>
              )}{' '}
              · dashboard: {o.dashboard.critical_items} critical, risk {o.dashboard.risk_index}/100
            </div>
          ))}
          <div className="text-mu text-xs">{out[0].notice}</div>
        </div>
      )}
      {out && out.length === 0 && !err && <div className="text-ok text-sm">Inventory restored to the seeded state.</div>}
      <div className="text-xs text-mu mt-2">
        Each scan goes browser → FastAPI → PostgreSQL (iot_events + inventory), refreshing alerts, priority and allocation.
      </div>
    </Card>
  )
}
