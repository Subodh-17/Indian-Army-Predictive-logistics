import { useEffect, useRef, useState } from 'react'
import { ApiError, get, post, qs, scenarioQs, useApi } from '../api'
import { useApp } from '../state'
import { useAuth } from '../auth'
import { hasDisruption, sameScenario } from '../router'
import { BASELINE, type Route, type Scenario, type SimResult } from '../types'
import { Btn, Card, DataTable, ErrorBox, Grid2, Loading, Note, PageHeader, StatusTag, useToast } from '../components/ui'
import ReportButton from '../components/ReportButton'
import { disruptionText, formatCover, fx, metricValue, roadLabel, weatherLabel } from '../format'
import { VEHICLE_SLIDER, sliderToVehicles, vehiclesToSlider } from '../simulationControls'
import RecommendedResponse from '../components/RecommendedResponse'

interface SavedRun {
  id: number
  created_at: string
  params: Scenario
}
interface Cmp {
  a: { id: number }
  b: { id: number }
  same_baseline: boolean
  note: string
  metrics: { metric: string; label: string; a: number; b: number; delta: number; delta_pct: number | null; better: 'a' | 'b' | 'same' }[]
}
const runLabel = (r: SavedRun) =>
  `#${r.id} · demand +${Math.round(r.params.demand * 100)}% · weather ${r.params.weather} · road ${r.params.road} · fleet ${Math.round(
    r.params.vehicles * 100
  )}%${disruptionText(r.params)}`

function CompareRuns({ tick }: { tick: number }) {
  const runs = useApi<SavedRun[]>('/api/simulation/runs?limit=20', tick)
  const [ids, setIds] = useState<{ a: string; b: string }>({ a: '', b: '' })
  const ready = ids.a !== '' && ids.b !== '' && ids.a !== ids.b
  const cmp = useApi<Cmp>(ready ? `/api/simulation/compare?a=${ids.a}&b=${ids.b}` : null)
  const list = runs.data ?? []
  return (
    <Card title="Compare saved scenarios" className="mb-3">
      {runs.loading ? (
        <Loading what="saved scenarios" />
      ) : runs.error ? (
        <ErrorBox error={runs.error} />
      ) : list.length < 2 ? (
        <p className="text-mu" data-testid="cmp-empty">
          Run at least two simulations to compare them side by side.
        </p>
      ) : (
        <>
          <div className="grid gap-3 md:grid-cols-2 mb-2 min-w-0">
            {(['a', 'b'] as const).map((k) => (
              <label key={k} className="text-xs text-mu min-w-0 block">
                Scenario {k.toUpperCase()}
                <br />
                <select
                  className="w-full max-w-full min-w-0 truncate mt-1"
                  value={ids[k]}
                  onChange={(e) => setIds({ ...ids, [k]: e.target.value })}
                  data-testid={`cmp-${k}`}
                >
                  <option value="">Choose…</option>
                  {list.map((r) => (
                    <option key={r.id} value={r.id}>
                      {runLabel(r)}
                    </option>
                  ))}
                </select>
              </label>
            ))}
          </div>
          {ids.a !== '' && ids.a === ids.b && (
            <p role="alert" className="text-wr text-sm">
              Choose two different runs.
            </p>
          )}
          {ready && cmp.loading && <Loading what="scenario comparison" />}
          {ready && !cmp.loading && cmp.error && <ErrorBox error={cmp.error} />}
          {ready && !cmp.loading && !cmp.error && cmp.data && (
            <div data-testid="cmp-result">
              <p role="status" className={`text-sm mb-2 ${cmp.data.same_baseline ? 'text-mu' : 'text-wr'}`}>
                {cmp.data.note}
              </p>
              <DataTable head={['Metric', 'A', 'B', 'B − A', 'Better']}>
                {cmp.data.metrics.map((m) => (
                  <tr key={m.metric}>
                    <td>{m.label}</td>
                    <td className="font-mono tabular-nums">{metricValue(m.metric, m.a)}</td>
                    <td className="font-mono tabular-nums">{metricValue(m.metric, m.b)}</td>
                    <td className="font-mono tabular-nums">
                      {m.delta > 0 ? '+' : ''}
                      {metricValue(m.metric, m.delta)}
                      {m.delta_pct !== null ? ` (${m.delta_pct > 0 ? '+' : ''}${m.delta_pct}%)` : ''}
                    </td>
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

const PRESETS: { label: string; s: Scenario }[] = [
  { label: 'Severe weather', s: { ...BASELINE, weather: 1 } },
  { label: 'Damaged roads', s: { ...BASELINE, road: 1 } },
  { label: 'Demand surge', s: { ...BASELINE, demand: 0.3 } },
  { label: 'Half the fleet', s: { ...BASELINE, vehicles: 0.5 } },
  { label: 'Supply 3 days late', s: { ...BASELINE, delay_days: 3 } },
  { label: 'Combined stress', s: { demand: 0.2, weather: 0.6, road: 0.5, vehicles: 0.75 } },
]

export default function Simulation() {
  const { route, scenario, applyScenario, resetScenario, navigate } = useApp()
  const { can } = useAuth()
  const { push } = useToast()
  const canRun = can('operator')
  const net = useApi<Route[]>('/api/routes')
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
    setBusy(true)
    setErr(null)
    try {
      const r = canRun
        ? await post<SimResult>('/api/simulation/run', {
            demand_increase: target.demand,
            weather_severity: target.weather,
            road_degradation: target.road,
            vehicle_availability: target.vehicles,
            ...(hasDisruption(target) && {
              closed_routes: target.closed_routes ?? [],
              closed_depots: target.closed_depots ?? [],
              delay_days: target.delay_days ?? 0,
            }),
          })
        : await get<SimResult>('/api/simulation/preview' + qs(scenarioQs(target)))
      // The web client is released before the API; an older API ignores closures and delays, which must not look like "no effect".
      if (hasDisruption(target) && r.params.delay_days === undefined)
        throw new ApiError(404, 'NOT_RELEASED', 'Closed routes, depots out of use and supply delays need a newer server version.')
      if (seq === runSeq.current) {
        setRes(r)
        setResScenario(target)
        setRunCount((c) => c + 1)
        // Record the preview under `?preview=` only. `?scenario=` means "applied to every screen", so writing it here would
        // let Back, reload or a shared link apply a scenario that was only simulated.
        navigate({ view: 'sim', preview: target }, { replace: true, preserveScroll: true })
        push(r.run_id === null ? 'Simulation finished (not saved)' : `Simulation run #${r.run_id} completed`, 'ok')
      }
      return r
    } catch (e) {
      if (seq === runSeq.current) {
        // The web client is released before the API; an API without the preview endpoint answers 404.
        setErr(
          !canRun && e instanceof ApiError && e.status === 404
            ? new ApiError(
                404,
                'NOT_RELEASED',
                'Trying a simulation without signing in needs a newer server version. You can still apply the scenario to all screens.'
              )
            : e instanceof ApiError
            ? e
            : new ApiError(0, 'UNKNOWN', String(e))
        )
      }
      return null
    } finally {
      if (seq === runSeq.current) {
        setBusy(false)
      }
    }
  }

  const slider = (label: string, id: string, min: number, max: number, val: number, set: (n: number) => void, text: string) => (
    <div className="grid gap-x-3 gap-y-1 items-center mb-4 grid-cols-[1fr_auto] sm:grid-cols-[150px_1fr_76px]">
      <label htmlFor={id} className="text-sm font-medium text-tx">
        {label}
      </label>
      <input
        id={id}
        type="range"
        min={min}
        max={max}
        step={1}
        value={val}
        disabled={busy}
        aria-valuetext={text}
        onChange={(e) => set(Number(e.target.value))}
        className="max-sm:order-last max-sm:col-span-2 max-md:min-h-[32px]"
      />
      <b className="text-sm text-tx text-right tabular-nums" data-testid={id + '-label'}>
        {text}
      </b>
    </div>
  )

  const closures = (label: string, key: 'closed_routes' | 'closed_depots', options: { id: string; text: string }[]) =>
    options.length > 0 && (
      <div role="group" aria-label={label} className="mb-4" data-testid={key}>
        <div className="text-sm font-medium text-tx mb-1.5">{label}</div>
        <div className="flex flex-wrap gap-2">
          {options.map((o) => {
            const on = p[key]?.includes(o.id) ?? false
            return (
              <Btn
                key={o.id}
                active={on}
                aria-pressed={on}
                disabled={busy}
                className="max-md:min-h-[44px]"
                onClick={() => setP({ ...p, [key]: on ? p[key]?.filter((x) => x !== o.id) : [...(p[key] ?? []), o.id] })}
              >
                {o.text}
              </Btn>
            )
          })}
        </div>
      </div>
    )

  const row = (l: string, k: string, f: (x: number) => string = (x) => fx(x), bad = 1) => {
    if (!res || res.after[k] === undefined) return null // an older API release does not send every figure
    const b = res.before[k],
      a = res.after[k],
      dv = a - b
    const isWorse = dv * bad > 0,
      isBetter = dv * bad < 0
    return (
      <tr key={k}>
        <td className="!whitespace-normal">{l}</td>
        <td className="tabular-nums font-mono">{f(b)}</td>
        <td className="tabular-nums font-mono font-semibold">{f(a)}</td>
        <td>
          <span
            className={`inline-block px-1.5 py-0.5 rounded font-mono text-xs font-semibold tabular-nums ${
              isWorse ? 'bg-cr/10 text-cr border border-cr/30' : isBetter ? 'bg-ok/10 text-ok border border-ok/30' : 'text-mu'
            }`}
          >
            {dv > 0 ? '+' : ''}
            {f(dv)}
          </span>
        </td>
      </tr>
    )
  }

  return (
    <div>
      <PageHeader title="Simulation" subtitle="Try a disruption against the current stock and fleet, and see what breaks first." />
      <Grid2 className="lg:grid-cols-[1fr_1fr] items-start">
        <Card title="Scenario controls">
          <div
            className="flex flex-wrap gap-2 mb-4 pb-4 border-b border-ln"
            role="group"
            aria-label="Ready-made scenarios"
            data-testid="sim-presets"
          >
            {PRESETS.map((x) => (
              <Btn
                key={x.label}
                active={sameScenario(p, x.s)}
                aria-pressed={sameScenario(p, x.s)}
                disabled={busy}
                onClick={() => setP(x.s)}
                className="max-md:min-h-[44px]"
              >
                {x.label}
              </Btn>
            ))}
          </div>
          {slider(
            'Demand increase',
            'sd',
            0,
            50,
            Math.round(p.demand * 100),
            (n) => setP({ ...p, demand: n / 100 }),
            '+' + Math.round(p.demand * 100) + '%'
          )}
          {slider(
            'Weather severity',
            'sw',
            0,
            100,
            Math.round(p.weather * 100),
            (n) => setP({ ...p, weather: n / 100 }),
            weatherLabel(p.weather)
          )}
          {slider('Road condition', 'sr', 0, 100, Math.round(p.road * 100), (n) => setP({ ...p, road: n / 100 }), roadLabel(p.road))}
          {slider(
            'Vehicle availability',
            'sv',
            VEHICLE_SLIDER.min,
            VEHICLE_SLIDER.max,
            vehiclesToSlider(p.vehicles),
            (n) => setP({ ...p, vehicles: sliderToVehicles(n) }),
            vehiclesToSlider(p.vehicles) + '%'
          )}
          {slider('Supply delay', 'st', 0, 7, p.delay_days ?? 0, (n) => setP({ ...p, delay_days: n }), `${p.delay_days ?? 0} d`)}
          {closures(
            'Closed routes',
            'closed_routes',
            (net.data ?? []).map((r) => ({ id: r.id, text: `${r.id} to ${r.destination}` }))
          )}
          {closures(
            'Depots out of use',
            'closed_depots',
            [...new Set((net.data ?? []).map((r) => r.depot))].map((id) => ({ id, text: id }))
          )}
          <div className="flex flex-wrap gap-2">
            <Btn
              primary
              disabled={busy}
              onClick={() => {
                void run(p)
              }}
            >
              {busy ? 'Running…' : 'Run simulation'}
            </Btn>
            <Btn
              disabled={busy}
              onClick={async () => {
                if (!canRun && !hasDisruption(p)) {
                  applyScenario(p)
                  push('Scenario applied across views', 'info')
                  return
                }
                const hasMatch = res !== null && resScenario !== null && sameScenario(resScenario, p)
                const r = hasMatch ? res : await run(p)
                if (r) applyScenario(p)
              }}
            >
              Apply to all screens
            </Btn>
            <Btn
              disabled={busy}
              onClick={() => {
                setP(BASELINE)
                setRes(null)
                setResScenario(null)
                resetScenario()
                push('Scenario reset to baseline', 'info')
              }}
            >
              Reset
            </Btn>
          </div>
          {err && (
            <div className="mt-3">
              <ErrorBox error={err} />
            </div>
          )}
          {!canRun && (
            <p role="note" data-testid="sim-readonly" className="mt-3 text-mu text-sm">
              You can run any simulation. Results are saved for comparison only for signed-in operators.
            </p>
          )}
          <Note>Each run is calculated by the server against the current inventory{canRun ? ' and saved' : ''}.</Note>
        </Card>

        {!res ? (
          <Card title="Before and after">
            <p className="text-soft m-0 text-base">
              Pick a ready-made scenario or set the controls, then run the simulation. You will see how stock risk, travel times, route risk
              and the dispatch plan change against the baseline.
            </p>
          </Card>
        ) : (
          <Card title="Before and after">
            <div className="grid grid-cols-2 gap-x-4 gap-y-3 mb-4" data-testid="sim-headline">
              {(
                [
                  ['Critical items', 'critical_items'],
                  ['Needs not fully covered', 'unmet_items'],
                  ['Critical items below minimum', 'critical_below_minimum'],
                  ['Overall risk (0-100)', 'overall_risk_index'],
                ] as const
              )
                .filter(([, k]) => res.after[k] !== undefined)
                .map(([l, k]) => {
                  const b = res.before[k],
                    a = res.after[k]
                  const mixed = k === 'unmet_items' && a < b && (res.smaller_deliveries ?? []).length > 0 // fewer short needs, but some bases get less
                  return (
                    <div key={k}>
                      <div className="text-xs text-mu">{l}</div>
                      <div className="text-lg font-semibold tabular-nums">
                        {fx(b)}{' '}
                        <span aria-hidden className="text-mu font-normal">
                          →
                        </span>
                        <span className="sr-only"> to </span> {fx(a)}
                      </div>
                      <div className={`text-xs ${a > b ? 'text-cr' : mixed ? 'text-wr' : a < b ? 'text-ok' : 'text-mu'}`}>
                        {a > b
                          ? `worse by ${fx(a - b)}`
                          : mixed
                          ? `${fx(b - a)} fewer, but some deliveries shrink`
                          : a < b
                          ? `better by ${fx(b - a)}`
                          : 'no change'}
                      </div>
                    </div>
                  )
                })}
            </div>
            {(res.smaller_deliveries ?? []).length > 0 && (
              <div className="mb-4 text-sm" data-testid="sim-losses">
                <div className="text-cr font-semibold">These deliveries shrink (scenario units)</div>
                <ul className="m-0 mt-1 pl-4 list-disc">
                  {res.smaller_deliveries?.map((x) => (
                    <li key={x.location + x.supply}>
                      {x.supply} to {x.location}: {fx(x.before)} → {fx(x.after)}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <DataTable compact label="All figures before and after" head={['Metric', 'Before', 'After', 'Change']}>
              {row('Critical items', 'critical_items')}
              {row('Warning items', 'warning_items')}
              {row('Shortage-risk locations', 'shortage_locations')}
              {row('Fleet capacity (scenario units)', 'transport_capacity', undefined, -1)}
              {row('Mean route risk (0–100)', 'mean_route_risk', (x) => fx(x, 0))}
              {row('Mean ETA delay (h)', 'mean_eta_delay_h', (x) => fx(x, 1))}
              {row('Overall risk index', 'overall_risk_index')}
              {row('Needs not fully covered', 'unmet_items')}
              {row('Critical items below minimum', 'critical_below_minimum')}
              {row('Run out before delivery', 'out_before_delivery')}
            </DataTable>
            {resScenario && (
              <div className="my-3">
                <ReportButton scenario={resScenario} />
              </div>
            )}
            <Note>
              {res.locations.map((l) => (
                <span key={l.id}>
                  {l.id}: <StatusTag s={l.before} /> → <StatusTag s={l.after} /> ({formatCover(l.days_before)} → {formatCover(l.days_after)}{' '}
                  d)
                </span>
              ))}
            </Note>
          </Card>
        )}
      </Grid2>

      {res && (
        <>
          <RecommendedResponse res={res} />
          <Card title="Why the risk changed" className="mb-3">
            <ul className="list-disc pl-5 mt-1.5 space-y-1.5" data-testid="sim-why">
              {res.explanation.map((x, i) => (
                <li key={i}>{x}</li>
              ))}
            </ul>
          </Card>
          <Card title="Travel time and route risk, before and after" className="mb-3">
            <DataTable head={['Route', 'ETA before (h)', 'ETA after (h)', 'Δ ETA', 'Risk before', 'Risk after']}>
              {res.routes.map((r) => (
                <tr key={r.id}>
                  <td className="font-mono">{r.id}</td>
                  <td className="font-mono tabular-nums">{r.eta_before.toFixed(1)}</td>
                  <td className="font-mono tabular-nums">{r.blocked_reason ? 'closed' : r.eta_after.toFixed(1)}</td>
                  <td className={`font-mono tabular-nums ${r.eta_after > r.eta_before ? 'text-cr' : ''}`}>
                    {r.blocked_reason ? '—' : (r.eta_after - r.eta_before >= 0 ? '+' : '') + (r.eta_after - r.eta_before).toFixed(1)}
                  </td>
                  <td className="font-mono tabular-nums">{r.risk_before}</td>
                  <td className="font-mono tabular-nums">{r.blocked_reason ? '—' : r.risk_after}</td>
                </tr>
              ))}
            </DataTable>
            <Note>
              Apply the scenario to all screens to inspect recalculated priorities, allocations, and route comparison across Dashboard and
              Map.
            </Note>
          </Card>
        </>
      )}

      <CompareRuns tick={runCount} />
    </div>
  )
}
