import { useState } from 'react'
import { ApiError, post, useApi } from '../api'
import { useAuth } from '../auth'
import { useApp } from '../state'
import { fx } from '../format'
import { buildActions } from '../recommend'
import type { Allocation, Dashboard, Priority, Route } from '../types'
import { Async, Btn, Card, DataTable, ErrorBox, KV, Note, PageHeader, Tag } from '../components/ui'
import DecisionFlow from '../components/DecisionFlow'
import type { ModelsStatus } from '../components/ModelRoles'

type M = { wape: number; mae: number; rmse: number; bias: number }
interface Evaluation {
  available: boolean
  disclosure: string
  reports: {
    benchmark_forecast: {
      data: { shape: number[]; provenance: { dataset: string; licence: string; attribution: string; nature: string } }
      selected: { num_leaves: number; objective: string; best_iteration: number }
      test: {
        n_rows: number
        overall: Record<string, M>
        by_horizon_bucket: Record<string, Record<string, { wape: number }>>
        best_baseline: string
        rel_wape_improvement_vs_baseline_95ci: Record<string, number[]>
        interval_coverage: Record<string, number>
        items_where_lightgbm_beats_best_baseline: string
      }
      resources: Record<string, number | string>
    } | null
    scenario_forecast: {
      protocol: { rows: number; series: number; note: string }
      overall: Record<string, M>
      promotion: { status: string; reason: string | null }
      interval_coverage: Record<string, Record<string, number>>
    } | null
    shortage_benchmark: {
      label_definition: string
      test_onset_population: Record<
        string,
        { base_rate: number; roc_auc: number; pr_auc: number; brier: number; ece: number; precision?: number; recall?: number }
      >
      test_all_days_context: { share_of_positive_days_that_are_onset: number }
    } | null
    supply_csv_profile: { rows: number; conclusion: string } | null
  }
}

const NAME: Record<string, string> = {
  lightgbm: 'Trained LightGBM',
  random_forest: 'Random Forest (same features)',
  'statistical_ewma (existing)': 'Statistical baseline (existing)',
  naive_last: 'Last value',
  seasonal_naive_7: 'Seasonal naive (7 d)',
  trailing_mean_28: 'Trailing 28-day mean',
  ml_plain: 'Trained model (plain)',
  ml_weather_adapter: 'Trained model + weather adapter',
  lightgbm_calibrated: 'LightGBM, calibrated',
  lightgbm_uncalibrated: 'LightGBM, uncalibrated',
  lightgbm_stock_only: 'LightGBM, stock-only inputs',
  logistic_regression: 'Logistic regression',
  cover_days_rule_logistic: 'Days-of-cover rule (calibrated)',
  constant_base_rate: 'Constant base rate',
}
const pc = (v: number, d = 2) => (v * 100).toFixed(d) + '%'

const SERIES = [
  ['demand', 'Daily demand'],
  ['on_hand', 'Daily on-hand stock'],
  ['in_transit', 'Daily in-transit quantity'],
  ['backlog', 'Daily backlog'],
  ['new_backlog', 'Daily new backlog'],
] as const
interface Score {
  applicable: boolean
  reason?: string
  probability?: number
  horizon_days?: number
  threshold?: number
  flag?: boolean
  model: string
}
const parseSeries = (t: string) =>
  t
    .split(/[\s,;]+/)
    .filter(Boolean)
    .map(Number)

function ShortageCheck() {
  const { user } = useAuth()
  const [txt, setTxt] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<ApiError | null>(null)
  const [res, setRes] = useState<Score | null>(null)
  async function run() {
    setBusy(true)
    setErr(null)
    setRes(null)
    try {
      const body = Object.fromEntries(SERIES.map(([k]) => [k, parseSeries(txt[k] ?? '')]))
      if (SERIES.some(([k]) => (body[k] as number[]).some(Number.isNaN))) {
        throw new ApiError(0, 'LOCAL_VALIDATION', 'Every value must be a number (separate values with commas, spaces or new lines).')
      }
      setRes(await post<Score>('/api/ml/shortage-risk', body))
    } catch (e) {
      setErr(e instanceof ApiError ? e : new ApiError(0, 'UNKNOWN', String(e)))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Card title="4 · Shortage-onset check for a benchmark-format record" className="mb-3">
      <p className="text-sm mb-2">
        Enter five equally long daily histories (at least 28 days, oldest first, last value = today) for one item at one node. The trained
        model returns the probability that a backlog <b>begins within 7 days</b>. This check is independent of the application's inventory.
      </p>
      <div className="grid gap-2 md:grid-cols-2" data-testid="shortage-form">
        {SERIES.map(([k, label]) => (
          <label key={k} className="text-sm text-soft">
            {label}
            <textarea
              rows={2}
              className="w-full mt-1 font-mono text-sm"
              value={txt[k] ?? ''}
              onChange={(e) => setTxt({ ...txt, [k]: e.target.value })}
              spellCheck={false}
            />
          </label>
        ))}
      </div>
      <div className="mt-2 flex items-center gap-3 flex-wrap">
        <Btn primary disabled={busy || !user || SERIES.some(([k]) => !(txt[k] ?? '').trim())} onClick={() => void run()}>
          {busy ? 'Scoring…' : 'Score record'}
        </Btn>
        {!user && (
          <span className="text-mu text-xs font-mono">
            Sign-in required to score custom records. The model reports above are open to everyone.
          </span>
        )}
      </div>
      {err && (
        <div className="mt-2">
          <ErrorBox error={err} />
        </div>
      )}
      {res &&
        (res.applicable ? (
          <div role="status" className="mt-2.5 border-l-[3px] border-ac pl-3 bg-ins py-2 text-sm rounded" data-testid="shortage-result">
            Shortage-onset probability within {res.horizon_days} days:{' '}
            <b className="text-act">{((res.probability ?? 0) * 100).toFixed(1)}%</b> · decision threshold{' '}
            {((res.threshold ?? 0) * 100).toFixed(1)}% →{' '}
            <Tag tone={res.flag ? 'cr' : 'ok'}>{res.flag ? 'Above threshold' : 'Below threshold'}</Tag>{' '}
            <span className="text-mu block sm:inline mt-1 sm:mt-0">({res.model}; calibrated on the benchmark, not on real operations)</span>
          </div>
        ) : (
          <div role="status" className="mt-2.5 text-wr text-sm bg-ins border border-wr/30 p-2 rounded" data-testid="shortage-result">
            Not applicable: {res.reason}.
          </div>
        ))}
    </Card>
  )
}

export default function Models() {
  const { sq, refreshKey } = useApp()
  const ev = useApi<Evaluation>('/api/ml/evaluation', refreshKey)
  const md = useApi<ModelsStatus>('/api/ml/models', refreshKey)
  const dash = useApi<Dashboard>('/api/dashboard' + sq, refreshKey)
  const prio = useApi<Priority[]>('/api/priority' + (sq ? sq + '&' : '?') + 'limit=3', refreshKey)
  const alloc = useApi<Allocation>('/api/allocation' + sq, refreshKey)
  const routes = useApi<Route[]>('/api/routes' + sq, refreshKey)
  const actions = buildActions(prio.data, alloc.data, routes.data, 3)

  return (
    <div>
      <PageHeader title="Models" subtitle="How well the forecast and shortage models did when measured, and which one is in use." />

      <div role="note" className="border border-ac bg-ins p-3.5 mb-3 text-sm rounded" data-testid="benchmark-disclosure">
        <div className="flex items-center gap-1.5 mb-1">
          <b className="text-act text-sm">Read this first</b>
        </div>
        <div className="leading-relaxed text-soft">
          ISOMORPH is a <b>simulator-generated research benchmark</b>, not observed logistics operations. Scores below measure performance
          on that benchmark and on this application's illustrative scenario.
        </div>
      </div>

      <DecisionFlow dash={dash.data} prio={prio.data} alloc={alloc.data} actions={actions} />

      <Async state={md} what="model registry">
        {(m) => (
          <Card title="Model registry" className="mb-3">
            <KV
              rows={[
                [
                  'Active forecast model',
                  <span data-testid="registry-active">
                    {m.active_forecast_model.model_id}{' '}
                    <Tag tone={m.active_forecast_model.family === 'machine_learning' ? 'ok' : ''}>
                      {m.active_forecast_model.family === 'machine_learning' ? 'Trained model' : 'Statistical'}
                    </Tag>
                  </span>,
                ],
                ['Configured mode', m.mode],
                [
                  'Trained demand model',
                  m.demand_forecast.loaded
                    ? `${m.demand_forecast.artefact?.model_id} · ${m.demand_forecast.promotion?.status ?? 'no decision'}`
                    : `unavailable (${m.demand_forecast.error})`,
                ],
                [
                  'Shortage-risk model',
                  m.shortage_risk.loaded ? m.shortage_risk.artefact?.model_id : `unavailable (${m.shortage_risk.error})`,
                ],
              ]}
            />
            {m.active_forecast_model.fallback_reason && <Note>{m.active_forecast_model.fallback_reason}</Note>}
            <Note>{m.shortage_risk.note}</Note>
          </Card>
        )}
      </Async>

      <Async state={ev} what="evaluation reports">
        {(e) => {
          const b = e.reports.benchmark_forecast,
            s = e.reports.scenario_forecast,
            h = e.reports.shortage_benchmark,
            c = e.reports.supply_csv_profile
          return (
            <>
              {!e.available && (
                <div role="status" className="border border-ln bg-pn p-4 mb-3">
                  Evaluation reports are not present. Run the training pipeline (see ml/README.md).
                </div>
              )}
              {b && (
                <Card title="1 · Demand forecast · Benchmark test split (chronological)" className="mb-3">
                  <DataTable
                    label="Demand forecast benchmark metrics"
                    head={['Model', 'WAPE', 'MAE', 'RMSE', 'Bias', 'WAPE d1–7', 'WAPE d8–14', 'WAPE d15–30']}
                  >
                    {Object.entries(b.test.overall).map(([k, v]) => (
                      <tr key={k}>
                        <td>
                          {NAME[k] ?? k}
                          {k === b.test.best_baseline && (
                            <>
                              {' '}
                              <Tag>Best baseline</Tag>
                            </>
                          )}
                        </td>
                        <td className="font-mono tabular-nums">{pc(v.wape)}</td>
                        <td className="font-mono tabular-nums">{v.mae.toFixed(1)}</td>
                        <td className="font-mono tabular-nums">{v.rmse.toFixed(1)}</td>
                        <td className="font-mono tabular-nums">{pc(v.bias)}</td>
                        {['h01_07', 'h08_14', 'h15_30'].map((x) => (
                          <td key={x} className="font-mono tabular-nums">
                            {pc(b.test.by_horizon_bucket[x][k].wape)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </DataTable>
                  <Note>
                    <span>Rows: {fx(b.test.n_rows)} (items × origins × horizons 1–30)</span>
                    <span>
                      Improvement vs best baseline, 95% CI: {pc(b.test.rel_wape_improvement_vs_baseline_95ci[b.test.best_baseline][0], 1)}{' '}
                      to {pc(b.test.rel_wape_improvement_vs_baseline_95ci[b.test.best_baseline][1], 1)}
                    </span>
                    <span>Items improved: {b.test.items_where_lightgbm_beats_best_baseline}</span>
                    <span>80% interval coverage on test: {pc(b.test.interval_coverage.test_overall, 1)}</span>
                  </Note>
                  <Note>
                    <span>Latency {String(b.resources.lightgbm_latency_ms_30_horizons_median)} ms per series</span>
                    <span>Model file {String(b.resources.model_file_kb)} KB</span>
                    <span>Training {String(b.resources.train_seconds_best_config)} s</span>
                  </Note>
                  <Note>
                    WAPE = Σ|actual − forecast| / Σ actual. The statistical model was run on the benchmark with its weather term disabled
                    (no weather series exists there).
                  </Note>
                </Card>
              )}
              {s && (
                <Card title="2 · Same models on this illustrative scenario (rolling-origin holdout)" className="mb-3">
                  <DataTable label="Illustrative scenario rolling-origin holdout" head={['Model', 'WAPE (d1–30)', 'MAE', 'RMSE']}>
                    {Object.entries(s.overall).map(([k, v]) => (
                      <tr key={k}>
                        <td>{NAME[k] ?? k}</td>
                        <td className="font-mono tabular-nums">{pc(v.wape)}</td>
                        <td className="font-mono tabular-nums">{v.mae.toFixed(1)}</td>
                        <td className="font-mono tabular-nums">{v.rmse.toFixed(1)}</td>
                      </tr>
                    ))}
                  </DataTable>
                  <Note>
                    <span data-testid="promotion-status">
                      Promotion decision: <b>{s.promotion.status.replace('_', ' ').toUpperCase()}</b>
                    </span>
                  </Note>
                  {s.promotion.reason && <Note>{s.promotion.reason}</Note>}
                  <Note>
                    {s.protocol.note}. {fx(s.protocol.series)} series, {fx(s.protocol.rows)} forecast rows.
                  </Note>
                </Card>
              )}
              {h && (
                <Card title="3 · Shortage-onset risk · Benchmark test (7-day, item-days with no backlog)" className="mb-3">
                  <DataTable
                    label="Shortage-onset risk benchmark metrics"
                    head={['Model', 'ROC-AUC', 'PR-AUC', 'Brier', 'Calibration error (ECE)']}
                  >
                    {Object.entries(h.test_onset_population).map(([k, v]) => (
                      <tr key={k}>
                        <td>{NAME[k] ?? k}</td>
                        <td className="font-mono tabular-nums">{v.roc_auc.toFixed(3)}</td>
                        <td className="font-mono tabular-nums">{v.pr_auc.toFixed(3)}</td>
                        <td className="font-mono tabular-nums">{v.brier.toFixed(4)}</td>
                        <td className="font-mono tabular-nums">{v.ece.toFixed(4)}</td>
                      </tr>
                    ))}
                  </DataTable>
                  <Note>
                    Target: {h.label_definition}. Only {pc(h.test_all_days_context.share_of_positive_days_that_are_onset, 0)} of
                    shortage-risk days are onsets; the rest are continuing backlogs that persistence already predicts.
                  </Note>
                  <Note>
                    This model needs backlog and in-transit histories that the illustrative scenario does not have, so it does not drive the
                    application's inventory status.
                  </Note>
                </Card>
              )}
              <ShortageCheck />
              <Card title="5 · Data sources, licences and limitations">
                <KV
                  rows={[
                    [
                      'ISOMORPH Sample',
                      <span className="font-normal">
                        {b?.data.provenance.nature ?? 'simulator-generated research benchmark'}. Licence{' '}
                        {b?.data.provenance.licence ?? 'CC-BY-4.0'}. {b?.data.provenance.attribution}
                      </span>,
                    ],
                    [
                      'Training target',
                      <span className="font-normal">
                        Observed daily demand counts (daily_records.demand). The file demand_signals.npy holds the simulator's latent
                        intensity and is not used as a target.
                      </span>,
                    ],
                    ['Supply optimisation CSV', <span className="font-normal">{c ? c.conclusion : 'Profile report unavailable.'}</span>],
                    [
                      'Illustrative scenario',
                      <span className="font-normal">
                        Fictional locations, simulated consumption with its weather, and simulated IoT telemetry. Ground and weather on the
                        routes are measured. Not operational records.
                      </span>,
                    ],
                    [
                      'Not validated',
                      <span className="font-normal">
                        Route-disruption prediction (no outcome labels exist in any supplied dataset) and accuracy on real operations.
                      </span>,
                    ],
                  ]}
                />
              </Card>
            </>
          )
        }}
      </Async>
    </div>
  )
}
