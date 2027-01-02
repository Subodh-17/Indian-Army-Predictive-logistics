import { useEffect, useState } from 'react'
import { usePalette } from '../theme'
import { DEFAULT_SUPS, useApi, useCatalog, qs } from '../api'
import { useApp } from '../state'
import { Async, Btn, Card, KV, Kpi, PageHeader, Tag } from '../components/ui'
import { LineChartBox } from '../components/Charts'
import { fx, plainFallback, utcStamp } from '../format'
import ModelRoles, { measuredError, MeasuredErrorKpis, type ModelsStatus, type ScenarioEval } from '../components/ModelRoles'

interface Fc {
  location: string | null
  supply: string | null
  horizon: number
  model: {
    id: string
    family: 'machine_learning' | 'statistical'
    label: string
    series_by_model: Record<string, number>
    series_on_statistical_fallback: number
    fallback_reason: string | null
    configured_mode: string
    generated_at: string | null
    history_through: string
    interval: { level: number; source: string }
  }
  trained_model_preview: { model_id: string; dates: string[]; values: number[]; note: string } | null
  history: { date: string; actual: number; fit: number | null }[]
  forecast: { date: string; value: number; lo: number; hi: number }[]
  totals: { d7: number; d14: number; d30: number }
  hist_mean_per_day: number
  backtest: { mape: number; rmse: number; coefficient_of_variation: number; interval_coverage: number; window_days: number; kind: string }
  methodology: Record<string, any>
}

export default function Forecast() {
  const pal = usePalette()
  const { route, navigate, scenarioActive, refreshKey } = useApp()
  const { locs: LOCS, sups: SUPS } = useCatalog(refreshKey)
  const [loc, setLoc] = useState(route.loc ?? '')
  const [supChoice, setSup] = useState(route.sup ?? '')
  const sup = supChoice || DEFAULT_SUPS.find((s) => SUPS.includes(s)) || SUPS[0] // one supply at a time: quantities of different supplies are never added together
  const [hz, setHz] = useState<7 | 14 | 30>(route.h ?? 14)

  useEffect(() => {
    setLoc(route.loc ?? '')
    setSup(route.sup ?? '')
    setHz(route.h ?? 14)
  }, [route.loc, route.sup, route.h])

  function updateFilters(nextLoc: string, nextSup: string, nextHz: 7 | 14 | 30) {
    setLoc(nextLoc)
    setSup(nextSup)
    setHz(nextHz)
    navigate({ view: 'fc', loc: nextLoc || undefined, sup: nextSup || undefined, h: nextHz }, { replace: true, preserveScroll: true })
  }

  const fc = useApi<Fc>('/api/forecast' + qs({ location: loc, supply: sup, horizon: hz }), refreshKey)
  const models = useApi<ModelsStatus>('/api/ml/models', refreshKey)
  const ev = useApi<{ reports: { scenario_forecast: ScenarioEval | null } }>('/api/ml/evaluation', refreshKey)

  return (
    <div>
      <PageHeader
        title="Forecast"
        subtitle="How much each base is expected to use, and how far to trust that figure."
        meta={
          fc.data ? (
            <>
              <span>
                Model:{' '}
                <b className="text-tx" data-testid="forecast-model-id">
                  {fc.data.model.id}
                </b>
              </span>
              <span>Generated: {utcStamp(fc.data.model.generated_at)}</span>
              <span>History through: {fc.data.model.history_through}</span>
              <span>Horizon: {fc.data.horizon} d</span>
            </>
          ) : undefined
        }
      />

      <div className="panel px-3.5 py-2.5 mb-3 flex flex-wrap gap-3 items-center" role="group" aria-label="Forecast filters">
        <div className="flex items-center gap-1.5">
          <label className="text-mu text-sm" htmlFor="fl">
            Base
          </label>
          <select id="fl" value={loc} onChange={(e) => updateFilters(e.target.value, sup, hz)}>
            <option value="">All bases</option>
            {LOCS.map((l) => (
              <option key={l}>{l}</option>
            ))}
          </select>
        </div>
        <div className="flex items-center gap-1.5">
          <label className="text-mu text-sm" htmlFor="ft">
            Supply
          </label>
          <select id="ft" value={sup} onChange={(e) => updateFilters(loc, e.target.value, hz)}>
            {SUPS.map((l) => (
              <option key={l}>{l}</option>
            ))}
          </select>
        </div>
        <div className="flex items-center gap-1.5 ml-auto">
          <span className="text-mu text-sm mr-1">Horizon</span>
          {([7, 14, 30] as const).map((k) => (
            <Btn
              key={k}
              active={hz === k}
              aria-pressed={hz === k}
              className="max-md:min-h-[44px]"
              onClick={() => updateFilters(loc, sup, k)}
            >
              {k}-day
            </Btn>
          ))}
        </div>
      </div>

      {scenarioActive && (
        <div
          role="note"
          className="border border-info/50 bg-info/10 text-tx px-3.5 py-2 mb-4 text-sm rounded"
          data-testid="forecast-baseline-note"
        >
          This page shows the baseline forecast. The scenario you applied changes the Dashboard, Map and Inventory figures, not this one.
        </div>
      )}

      <Async state={fc} what="forecast">
        {(f) => {
          const m = f.methodology
          const err = measuredError(models.data, ev.data?.reports.scenario_forecast ?? null)
          const ml = f.model.family === 'machine_learning'
          const horizonTotal = f.forecast.reduce((t, x) => t + x.value, 0)
          const perDay = horizonTotal / f.forecast.length
          const change = f.hist_mean_per_day > 0 ? (perDay / f.hist_mean_per_day - 1) * 100 : 0
          return (
            <>
              <div className="grid gap-3 mb-4 grid-cols-2 lg:grid-cols-4">
                <Kpi label={`Expected use, next ${f.horizon} days`} value={fx(horizonTotal)} sub={`scenario units of ${f.supply ?? sup}`} />
                <Kpi
                  label="Per day"
                  value={fx(perDay)}
                  sub={`${change > 0 ? '+' : ''}${fx(change, 1)}% against the last 30 days (${fx(f.hist_mean_per_day)})`}
                  tone={change >= 10 ? 'wr' : ''}
                />
                <MeasuredErrorKpis
                  err={err}
                  oneDay={f.backtest.mape}
                  windowDays={f.backtest.window_days}
                  loading={models.loading || ev.loading}
                />
              </div>

              <Card
                title={`Daily use at ${f.location || 'all bases'}, ${f.supply ?? sup}`}
                meta={`${f.horizon}-day outlook`}
                className="mb-4"
              >
                <LineChartBox
                  height={340}
                  zoom
                  label={`Actual and forecast daily consumption, ${f.horizon}-day outlook, with ${Math.round(
                    f.model.interval.level * 100
                  )}% interval`}
                  data={
                    [
                      ...f.history.map((h) => ({ date: h.date, actual: h.actual, pred: h.fit })),
                      ...f.forecast.map((x, k) => ({
                        date: x.date,
                        pred: x.value,
                        band: [x.lo, x.hi] as number[],
                        ml: f.trained_model_preview?.values[k],
                      })),
                    ] as never
                  }
                  lines={[
                    { key: 'actual', name: 'Actual', color: pal.tx },
                    { key: 'pred', name: `${f.model.label} (fit / forecast)`, color: pal.accent, dashed: true },
                    ...(f.trained_model_preview
                      ? [{ key: 'ml', name: 'Trained ML model (preview, not active)', color: pal.ok, dashed: true }]
                      : []),
                  ]}
                  band={{ key: 'band', name: `${Math.round(f.model.interval.level * 100)}% interval` }}
                />
                <div className="text-xs text-mu mt-2">
                  Shaded band = {Math.round(f.model.interval.level * 100)}% interval from the active model. History shows out-of-sample
                  one-step fits. {fx(m.records)} historical records in PostgreSQL.
                </div>
              </Card>

              <div
                role="note"
                data-testid="model-attribution"
                className={`border p-3 mb-3 text-sm rounded ${ml ? 'border-ok/80 bg-ok/5' : 'border-ln bg-ins'}`}
              >
                <div className="flex flex-wrap items-center gap-2">
                  <Tag tone={ml ? 'ok' : ''}>{f.model.label.toUpperCase()}</Tag>
                  <b className="font-mono text-tx">{f.model.id}</b>
                  {f.model.series_on_statistical_fallback > 0 && (
                    <span className="text-wr text-xs font-mono">
                      ({f.model.series_on_statistical_fallback} series on statistical fallback)
                    </span>
                  )}
                </div>
                {f.model.fallback_reason && (
                  <div className="mt-1.5 text-soft text-sm">Why not the trained model: {plainFallback(f.model.fallback_reason)}</div>
                )}
                <div className="mt-1 text-mu text-xs">
                  Interval ({Math.round(f.model.interval.level * 100)}%): {f.model.interval.source}.
                </div>
              </div>

              <details className="panel p-4" data-testid="forecast-methodology">
                <summary className="cursor-pointer text-md font-semibold text-tx">How this forecast is made</summary>
                <div className="mt-3">
                  <ModelRoles m={models.data} sc={ev.data?.reports.scenario_forecast ?? null} />
                  <KV
                    rows={[
                      ['Method in use', <span className="font-normal">{m.method}</span>],
                      [
                        'Historical input signals',
                        <span className="font-normal">
                          Daily consumption per location × supply type over {m.history_days} days ({fx(m.records)} records). Selected:{' '}
                          {f.location || 'all 5 locations'} · {f.supply ?? sup}.
                        </span>,
                      ],
                      [
                        'Weather signal',
                        <span className="font-normal">
                          Simulated weather-severity index (0–1). Demand multiplier = 1 + sensitivity × 0.6 × index; sensitivity{' '}
                          {m.weather_sensitivity_range[0]}–{m.weather_sensitivity_range[1]} for this selection. Current index{' '}
                          {m.weather_index_now.toFixed(2)}; 30-day outlook peaks at {m.weather_outlook_peak.toFixed(2)} on day +
                          {m.weather_outlook_peak_day}.
                        </span>,
                      ],
                      ['Seasonality', <span className="font-normal">{m.seasonality}</span>],
                      [
                        'Measured error',
                        <span className="font-normal">
                          {err ? (
                            <>
                              Days 1 to 14: {(err.model * 100).toFixed(2)}% WAPE over all bases and supplies, against{' '}
                              {(err.naive * 100).toFixed(2)}% for repeating last week. One day ahead: {f.backtest.mape.toFixed(1)}% MAPE for
                              this selection ({f.backtest.kind}, last {f.backtest.window_days} days; days with zero actual demand are
                              excluded). Both are measured on generated scenario data.
                            </>
                          ) : (
                            'Not available.'
                          )}
                        </span>,
                      ],
                      [
                        'Interval check',
                        <span className="font-normal">
                          {f.backtest.interval_coverage.toFixed(0)}% of the last 60 actuals fell inside ±1.28σ of the one-step backtest
                          error. The same 60 days set that error, so this is not an independent test.
                        </span>,
                      ],
                      [
                        'Demand variability',
                        <span className="font-normal">
                          Coefficient of variation {f.backtest.coefficient_of_variation.toFixed(1)}% over the last 60 days.
                        </span>,
                      ],
                      ['Accuracy caveat', <span className="font-normal">{m.accuracy_caveat}</span>],
                    ]}
                  />
                </div>
              </details>
            </>
          )
        }}
      </Async>
    </div>
  )
}
