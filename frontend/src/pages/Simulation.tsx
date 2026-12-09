import { useEffect, useRef, useState } from 'react'
import { ApiError, post, useApi } from '../api'
import { useApp } from '../state'
import { useAuth } from '../auth'
import { sameScenario } from '../router'
import { BASELINE, type Scenario, type SimResult } from '../types'
import { Btn, Card, DataTable, ErrorBox, Grid2, Loading, Note, PageHeader, StatusTag, useToast } from '../components/ui'
import { fx, roadLabel, weatherLabel } from '../format'
import { VEHICLE_SLIDER, sliderToVehicles, vehiclesToSlider } from '../simulationControls'
import RecommendedResponse from '../components/RecommendedResponse'

interface SavedRun { id: number; created_at: string; params: { demand: number; weather: number; road: number; vehicles: number } }
interface Cmp {
  a: { id: number }; b: { id: number }; same_baseline: boolean; note: string
  metrics: { metric: string; label: string; a: number; b: number; delta: number; delta_pct: number | null; better: 'a' | 'b' | 'same' }[]
}
const runLabel = (r: SavedRun) => `#${r.id} · demand +${Math.round(r.params.demand * 100)}% · weather ${r.params.weather} · road ${r.params.road} · fleet ${Math.round(r.params.vehicles * 100)}%`

function CompareRuns({ tick }: { tick: number }) {
  const runs = useApi<SavedRun[]>('/api/simulation/runs?limit=20', tick)
  const [ids, setIds] = useState<{ a: string; b: string }>({ a: '', b: '' })
  const ready = ids.a !== '' && ids.b !== '' && ids.a !== ids.b
  const cmp = useApi<Cmp>(ready ? `/api/simulation/compare?a=${ids.a}&b=${ids.b}` : null)
  const list = runs.data ?? []
  return (
    <Card title="Compare saved scenarios" className="mb-3">
      {runs.loading ? <Loading what="saved scenarios" /> : runs.error ? <ErrorBox error={runs.error} /> : list.length < 2 ? <p className="text-mu" data-testid="cmp-empty">Run at least two simulations to compare them side by side.</p> : (
        <>
          <div className="grid gap-3 md:grid-cols-2 mb-2 min-w-0">
            {(['a', 'b'] as const).map(k => (
              <label key={k} className="text-xs text-mu min-w-0 block">
                Scenario {k.toUpperCase()}<br />
                <select className="w-full max-w-full min-w-0 truncate mt-1" value={ids[k]} onChange={e => setIds({ ...ids, [k]: e.target.value })} data-testid={`cmp-${k}`}>
                  <option value="">Choose…</option>
                  {list.map(r => <option key={r.id} value={r.id}>{runLabel(r)}</option>)}
                </select>
              </label>
            ))}
          </div>
          {ids.a !== '' && ids.a === ids.b && <p role="alert" className="text-wr text-sm">Choose two different runs.</p>}
          {ready && cmp.loading && <Loading what="scenario comparison" />}
          {ready && !cmp.loading && cmp.error && <ErrorBox error={cmp.error} />}
          {ready && !cmp.loading && !cmp.error && cmp.data && (
            <div data-testid="cmp-result">
              <p role="status" className={`text-sm mb-2 ${cmp.data.same_baseline ? 'text-mu' : 'text-wr'}`}>{cmp.data.note}</p>
              <DataTable head={['Metric', 'A', 'B', 'B − A', 'Better']}>
                {cmp.data.metrics.map(m => (
                  <tr key={m.metric}>
                    <td>{m.label}</td>
                    <td className="font-mono tabular-nums">{fx(m.a)}</td>
                    <td className="font-mono tabular-nums">{fx(m.b)}</td>
                    <td className="font-mono tabular-nums">{m.delta > 0 ? '+' : ''}{fx(m.delta)}{m.delta_pct !== null ? ` (${m.delta_pct > 0 ? '+' : ''}${m.delta_pct}%)` : ''}</td>
                    <td>{m.better === 'same' ? '—' : m.better.toUpperCase()}</td>
                  </tr>
                ))}
              </DataTable>
            </div>
          )}
        </>
      )}
    </Card>
  )
}

export default function Simulation() {
  const { route, scenario, applyScenario, resetScenario, navigate } = useApp()
  const { can } = useAuth()
  const { push } = useToast()
  const canRun = can('operator')
  const [p, setP] = useState<Scenario>(route.preview ?? route.scenario ?? scenario)
  const [res, setRes] = useState<SimResult | null>(null)
  const [resScenario, setResScenario] = useState<Scenario | null>(null)
  const runSeq = useRef(0)
  const [runCount, setRunCount] = useState(0)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<ApiError | null>(null)

  useEffect(() => {
    setP(route.preview ?? route.scenario ?? scenario)
  }, [route.preview, route.scenario, scenario])

  async function run(target: Scenario = p): Promise<SimResult | null> {
    const seq = ++runSeq.current
    setBusy(true); setErr(null)
    try {
      const r = await post<SimResult>('/api/simulation/run', {
        demand_increase: target.demand,
        weather_severity: target.weather,
        road_degradation: target.road,
        vehicle_availability: target.vehicles,
      })
      if (seq === runSeq.current) {
        setRes(r)
        setResScenario(target)
        setRunCount(c => c + 1)
        // Record the preview under `?preview=` only. `?scenario=` means "applied to every screen", so writing it here would
        // let Back, reload or a shared link apply a scenario that was only simulated.
        navigate({ view: 'sim', preview: target }, { replace: true, preserveScroll: true })
        push(`Simulation run #${r.run_id} completed`, 'ok')
      }
      return r
    } catch (e) {
      if (seq === runSeq.current) {
        setErr(e instanceof ApiError ? e : new ApiError(0, 'UNKNOWN', String(e)))
      }
      return null
    } finally {
      if (seq === runSeq.current) {
        setBusy(false)
      }
    }
  }

  const slider = (label: string, id: string, min: number, max: number, val: number, set: (n: number) => void, text: string) => (
    <div className="grid gap-2.5 items-center mb-3.5 sm:grid-cols-[160px_1fr_90px]">
      <label htmlFor={id} className="text-sm font-medium text-tx">{label}</label>
      <input id={id} type="range" min={min} max={max} step={1} value={val} disabled={busy} onChange={e => set(Number(e.target.value))} />
      <div className="bg-ins border border-ln px-2 py-0.5 rounded text-center">
        <b className="font-mono text-sm text-act" data-testid={id + '-label'}>{text}</b>
      </div>
    </div>
  )

  const row = (l: string, k: string, f: (x: number) => string = x => fx(x), bad = 1) => {
    if (!res) return null
    const b = res.before[k], a = res.after[k], dv = a - b
    const isWorse = dv * bad > 0, isBetter = dv * bad < 0
    return (
      <tr key={k}>
        <td>{l}</td>
        <td className="tabular-nums font-mono">{f(b)}</td>
        <td className="tabular-nums font-mono font-semibold">{f(a)}</td>
        <td>
          <span className={`inline-block px-1.5 py-0.5 rounded font-mono text-xs font-semibold tabular-nums ${isWorse ? 'bg-cr/10 text-cr border border-cr/30' : isBetter ? 'bg-ok/10 text-ok border border-ok/30' : 'text-mu'}`}>
            {dv > 0 ? '+' : ''}{f(dv)}
          </span>
        </td>
      </tr>
    )
  }

  return (
    <div>
      <PageHeader title="Simulation" subtitle="Test what-if demand, weather, road degradation, and fleet availability scenarios against current inventory." />
      <Grid2 className="lg:grid-cols-[1fr_1fr]">
        <Card title="Scenario controls">
          {slider('Demand increase', 'sd', 0, 50, Math.round(p.demand * 100), n => setP({ ...p, demand: n / 100 }), '+' + Math.round(p.demand * 100) + '%')}
          {slider('Weather severity', 'sw', 0, 100, Math.round(p.weather * 100), n => setP({ ...p, weather: n / 100 }), weatherLabel(p.weather))}
          {slider('Road condition', 'sr', 0, 100, Math.round(p.road * 100), n => setP({ ...p, road: n / 100 }), roadLabel(p.road))}
          {slider('Vehicle availability', 'sv', VEHICLE_SLIDER.min, VEHICLE_SLIDER.max, vehiclesToSlider(p.vehicles), n => setP({ ...p, vehicles: sliderToVehicles(n) }), vehiclesToSlider(p.vehicles) + '%')}
          <div className="flex flex-wrap gap-2">
            <Btn primary disabled={busy || !canRun} onClick={() => { void run(p) }}>{busy ? 'RUNNING…' : 'RUN SIMULATION'}</Btn>
            <Btn disabled={busy} onClick={async () => {
              if (!canRun) { applyScenario(p); push('Scenario applied across views', 'info'); return }
              const hasMatch = res !== null && resScenario !== null && sameScenario(resScenario, p)
              const r = hasMatch ? res : await run(p)
              if (r) applyScenario(p)
            }}>APPLY TO ALL SCREENS</Btn>
            <Btn disabled={busy} onClick={() => { setP(BASELINE); setRes(null); setResScenario(null); resetScenario(); push('Scenario reset to baseline', 'info') }}>RESET</Btn>
          </div>
          {err && <div className="mt-3"><ErrorBox error={err} /></div>}
          {!canRun && <p role="note" data-testid="sim-readonly" className="mt-3 text-wr text-sm">Running and saving a before/after simulation requires the operator role. You can still apply these settings to every screen to see recalculated figures.</p>}
          <Note>Each run is evaluated by the backend against the current inventory and stored as a simulation record.</Note>
        </Card>

        {!res ? (
          <Card title="Before vs After">
            <p className="text-soft m-0">Set the controls and press RUN SIMULATION. The engine recalculates shortage locations, inventory risk, ETA, route risk, transport capacity, allocation, and recommendations against the baseline.</p>
          </Card>
        ) : (
          <Card title="Before vs After">
            <DataTable head={['Metric', 'Before', 'After', 'Δ']}>
              {row('Critical items', 'critical_items')}{row('Warning items', 'warning_items')}{row('Shortage-risk locations', 'shortage_locations')}
              {row('Expected shortage (units, 14 d)', 'expected_shortage_units')}{row('Transport capacity (units)', 'transport_capacity', undefined, -1)}
              {row('Replenishment need (units)', 'transport_need')}{row('Capacity deficit (units)', 'capacity_deficit')}
              {row('Mean route risk (0–100)', 'mean_route_risk', x => fx(x, 0))}{row('Mean ETA delay (h)', 'mean_eta_delay_h', x => fx(x, 1))}
              {row('Overall risk index', 'overall_risk_index')}{row('Allocated units', 'allocated_units', undefined, -1)}{row('Unmet after allocation (units)', 'unmet_after_allocation')}
            </DataTable>
            <Note>{res.locations.map(l => <span key={l.id}>{l.id}: <StatusTag s={l.before} /> → <StatusTag s={l.after} /> ({l.days_before.toFixed(1)} → {l.days_after.toFixed(1)} d)</span>)}</Note>
          </Card>
        )}
      </Grid2>

      {res && (
        <>
          <RecommendedResponse res={res} />
          <Card title="Why the risk changed · Decision support" className="mb-3">
            <ul className="list-disc pl-5 mt-1.5 space-y-1.5" data-testid="sim-why">{res.explanation.map((x, i) => <li key={i}>{x}</li>)}</ul>
          </Card>
          <Card title="Route ETA and risk · Before vs After" className="mb-3">
            <DataTable head={['Route', 'ETA before (h)', 'ETA after (h)', 'Δ ETA', 'Risk before', 'Risk after']}>
              {res.routes.map(r => (
                <tr key={r.id}>
                  <td className="font-mono">{r.id}</td>
                  <td className="font-mono tabular-nums">{r.eta_before.toFixed(1)}</td>
                  <td className="font-mono tabular-nums">{r.eta_after.toFixed(1)}</td>
                  <td className={`font-mono tabular-nums ${r.eta_after > r.eta_before ? 'text-cr' : ''}`}>{(r.eta_after - r.eta_before >= 0 ? '+' : '') + (r.eta_after - r.eta_before).toFixed(1)}</td>
                  <td className="font-mono tabular-nums">{r.risk_before}</td>
                  <td className="font-mono tabular-nums">{r.risk_after}</td>
                </tr>
              ))}
            </DataTable>
            <Note>Apply the scenario to all screens to inspect recalculated priorities, allocations, and route comparison across Dashboard and Map.</Note>
          </Card>
        </>
      )}

      <CompareRuns tick={runCount} />
    </div>
  )
}
