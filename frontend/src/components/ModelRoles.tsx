import { fx } from '../format'
import { Card, Kpi, Tag } from './ui'

export interface ModelsStatus {
  mode: string
  active_forecast_model: { model_id: string; family: string; fallback_reason: string | null; adapter: string }
  demand_forecast: {
    loaded: boolean
    error: string | null
    promotion: { status: string; reason: string | null; best_variant?: string } | null
    artefact: { model_id: string; created_utc: string; training_dataset: string; licence: string } | null
  }
  shortage_risk: { loaded: boolean; error: string | null; artefact: { model_id: string } | null; note: string }
}
export interface ScenarioEval {
  overall: Record<string, { wape: number; mae: number; rmse: number }>
  by_horizon_bucket: Record<string, Record<string, { wape: number }>>
  promotion: { status: string; reason: string | null; best_variant: string }
}

const LABEL: Record<string, string> = {
  'statistical_ewma (existing)': 'Statistical baseline (EWMA)',
  ml_weather_adapter: 'Trained model + weather adapter',
  ml_plain: 'Trained model (plain)',
  naive_last: 'Last value',
  seasonal_naive_7: 'Seasonal naive (7 d)',
  trailing_mean_28: 'Trailing 28-day mean',
}

/** Error of the active forecast model over days 1 to 14 against repeating last week, from the evaluation report. */
export function measuredError(m: ModelsStatus | null, sc: ScenarioEval | null): { model: number; naive: number } | null {
  const a = m?.active_forecast_model,
    h14 = sc?.by_horizon_bucket?.h01_14
  if (!a || !h14) return null
  const model =
    h14[a.family !== 'machine_learning' ? 'statistical_ewma (existing)' : a.adapter === 'weather' ? 'ml_weather_adapter' : 'ml_plain']?.wape
  const naive = h14.seasonal_naive_7?.wape
  return model === undefined || naive === undefined ? null : { model, naive }
}

/** The one-day figure is shown only next to the 14-day figure and the weekly comparison: on its own it reads as better than the model is. */
export function MeasuredErrorKpis({
  err,
  oneDay,
  windowDays,
  loading,
}: {
  err: ReturnType<typeof measuredError>
  oneDay: number
  windowDays: number
  loading: boolean
}) {
  if (!err)
    return <Kpi label="Measured error" value={loading ? '…' : '—'} sub={loading ? 'Loading' : 'The measured error could not be loaded.'} />
  return (
    <>
      <Kpi
        label="Measured error, days 1 to 14"
        value={`${(err.model * 100).toFixed(1)}%`}
        sub={`Repeating last week gives ${(err.naive * 100).toFixed(1)}%. All bases and supplies, measured on generated scenario data.`}
      />
      <Kpi
        label="Measured error, one day ahead"
        value={`${oneDay.toFixed(1)}%`}
        sub={`This selection, last ${windowDays} days, measured on generated scenario data.`}
      />
    </>
  )
}

/** Which model drives the application, which model is only evaluated, and how the rule-based engine fits in. */
export default function ModelRoles({ m, sc }: { m: ModelsStatus | null; sc: ScenarioEval | null }) {
  const a = m?.active_forecast_model
  const ml = a?.family === 'machine_learning'
  const h14 = sc?.by_horizon_bucket?.h01_14
  return (
    <div className="mb-3" data-testid="model-roles">
      <div role="note" className="border border-act bg-ins p-3 mb-3 text-base">
        <b className="text-act text-sm">What is and is not machine learning here</b>
        <div className="mt-1">
          Demand forecasts come from the <b>{ml ? 'trained gradient-boosted model' : 'statistical baseline'}</b>. Shortage dates,
          priorities, routes and dispatch advice come from
          <b> fixed rules</b> applied to those forecasts, not from machine learning.
        </div>
      </div>
      <div className="grid gap-3 lg:grid-cols-3">
        <Card title="Active forecast model">
          <div className="mb-2">
            <Tag tone="ok">Drives the application</Tag> <Tag>{ml ? 'Trained model' : 'Fixed formula'}</Tag>
          </div>
          <p className="m-0 mb-2 font-mono text-sm" data-testid="active-model-id">
            {a?.model_id ?? 'unavailable'}
          </p>
          <p className="m-0 text-sm text-mu">
            Configured mode: {m?.mode ?? '—'}.{' '}
            {a?.fallback_reason ?? 'Selected by the configured mode and the recorded promotion decision.'}
          </p>
        </Card>
        <Card title="Trained model (LightGBM)">
          {m?.demand_forecast.loaded ? (
            <>
              <div className="mb-2">
                <Tag tone={m.demand_forecast.promotion?.status === 'promoted' ? 'ok' : 'wr'}>
                  {m.demand_forecast.promotion?.status === 'promoted' ? 'Promoted' : 'Not promoted'}
                </Tag>{' '}
                <Tag>Opt-in</Tag>
              </div>
              <p className="m-0 mb-1 text-sm">
                Artefact {m.demand_forecast.artefact?.model_id}, trained on {m.demand_forecast.artefact?.training_dataset} (
                {m.demand_forecast.artefact?.licence}).
              </p>
              <p className="m-0 text-sm text-mu">{m.demand_forecast.promotion?.reason ?? 'Passed the pre-registered promotion rule.'}</p>
            </>
          ) : (
            <p className="m-0 text-mu" role="status">
              Trained model unavailable{m?.demand_forecast.error ? `: ${m.demand_forecast.error}` : '.'} The statistical baseline is in use
              and is labelled as such.
            </p>
          )}
        </Card>
        <Card title="Error on this scenario, days 1–14 (WAPE)">
          {h14 ? (
            <div data-testid="model-metrics">
              {Object.entries(h14)
                .filter(([k]) => ['statistical_ewma (existing)', 'ml_weather_adapter', 'ml_plain', 'seasonal_naive_7'].includes(k))
                .map(([k, v]) => (
                  <div key={k} className="flex justify-between gap-3 border-b border-rowln py-1">
                    <span>{LABEL[k] ?? k}</span>
                    <b className="tabular-nums">{(v.wape * 100).toFixed(2)}%</b>
                  </div>
                ))}
              <p className="m-0 mt-2 text-sm text-mu">
                WAPE = Σ|actual − forecast| / Σ actual, rolling origins over this scenario's own history. The scenario is generated from the
                statistical model's structure, which favours it; see Model Evaluation.
              </p>
            </div>
          ) : (
            <p className="m-0 text-mu">
              Holdout report unavailable. Run <code>ml/evaluate_app_series.py</code>.
            </p>
          )}
          {sc && <p className="m-0 mt-1 text-xs text-mu">Series evaluated: {fx(50)} · origins every 3 days · horizons 1–30.</p>}
        </Card>
      </div>
    </div>
  )
}
