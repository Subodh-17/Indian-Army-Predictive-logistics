export const fx = (v: number | null | undefined, d = 0) =>
  v === null || v === undefined || !Number.isFinite(v)
    ? '—'
    : Number(v).toLocaleString('en-IN', { maximumFractionDigits: d, minimumFractionDigits: d })

/** Decimals of a scenario metric: days, hours, risk and the weather index differ by less than one between two runs; the rest are counts. */
const METRIC_DECIMALS: Record<string, number> = { mean_days_cover: 1, mean_route_risk: 1, mean_eta_delay_h: 1, weather_index: 2 }
export const metricValue = (metric: string, v: number | null | undefined) => fx(v, METRIC_DECIMALS[metric] ?? 0)

export const dd = (iso: string | null | undefined) => {
  if (!iso) return '—'
  const d = new Date(iso + (iso.length === 10 ? 'T00:00:00Z' : ''))
  if (Number.isNaN(d.getTime())) return '—'
  return `${d.getUTCDate()} ${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][d.getUTCMonth()]}`
}

// The API sends null when no stock-out falls within its planning limit (MAX_COVER_DAYS in services/inventory.py).
export const NO_STOCKOUT = 'No stock-out within 365 days'
export const formatCover = (days: number | null | undefined, d = 1): string =>
  days === null || days === undefined || !Number.isFinite(days) ? '>365' : days.toFixed(d)

export const utcStamp = (iso: string | null | undefined) => {
  if (!iso) return 'unknown'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return 'unknown'
  return d.toISOString().replace('T', ' ').slice(0, 16) + ' UTC'
}

export const utcDate = (iso: string | null | undefined) => {
  if (!iso) return 'unknown'
  return dd(iso.slice(0, 10)) + ' ' + iso.slice(0, 4)
}

export const forecastAgeDays = (iso: string | null | undefined, nowMs = Date.now()): number | null => {
  if (!iso) return null
  const ms = Date.parse(iso)
  if (!Number.isFinite(ms)) return null
  return Math.max(0, Math.floor((nowMs - ms) / 86_400_000))
}

export const STALE_THRESHOLD_DAYS = 7

/** Two clocks: the scenario date is fictional, the age of the forecasts is real elapsed time. Neither may stand in for the other. */
export const describeFreshness = (
  f: { historyThrough?: string | null; forecastsGeneratedAt?: string | null; scenarioNow?: string | null },
  nowMs = Date.now()
): { text: string; stale: boolean } => {
  const age = forecastAgeDays(f.forecastsGeneratedAt, nowMs)
  const stale = age !== null && age > STALE_THRESHOLD_DAYS
  return {
    stale,
    text: `${f.scenarioNow ? `Scenario date ${utcDate(f.scenarioNow)} · data` : 'Scenario data'} through ${utcDate(
      f.historyThrough
    )} · forecasts computed ${utcDate(f.forecastsGeneratedAt)}${stale ? ` (${age} d ago)` : ''}`,
  }
}

/** Semantic CSS token references for status and risk (never hardcoded hex, spec §3.3 / F-23). */
export const statusColor = (s: string | null) =>
  s === 'CRITICAL' ? 'rgb(var(--cr))' : s === 'WARNING' ? 'rgb(var(--wr))' : 'rgb(var(--ok))'

export const riskColor = (r: number) => (r < 0.3 ? 'rgb(var(--ok))' : r < 0.5 ? 'rgb(var(--wr))' : 'rgb(var(--cr))')

export const riskLevel = (r: number) => (r < 0.3 ? 'LOW' : r < 0.5 ? 'MODERATE' : 'HIGH')
export const weatherLabel = (v: number) => (v === 0 ? 'Normal' : v < 0.5 ? 'Elevated' : v < 1 ? 'Heavy' : 'Severe')
export const roadLabel = (v: number) => (v === 0 ? 'Good' : v < 0.5 ? 'Fair' : 'Poor')
export const statusGlyph = (s: string | null) => (s === 'CRITICAL' ? '!' : s === 'WARNING' ? '▲' : '✓')

/** Why a route cannot be used, in plain words; null for an open route. */
export const blockedText = (r: { feasible: boolean; blocked_reason?: string }): string | null =>
  r.feasible
    ? null
    : r.blocked_reason === 'DEPOT OUT OF USE'
    ? 'depot out of use'
    : r.blocked_reason === 'NO AVAILABLE VEHICLE'
    ? 'no vehicle'
    : 'closed'

/** The closed routes, depots out of use and supply delay of a scenario, ready to follow the other settings; '' without any. */
export const disruptionText = (s: { closed_routes?: string[]; closed_depots?: string[]; delay_days?: number }): string =>
  (s.closed_routes?.length ? ` · closed ${s.closed_routes.join(', ')}` : '') +
  (s.closed_depots?.length ? ` · out of use ${s.closed_depots.join(', ')}` : '') +
  (s.delay_days ? ` · supply ${s.delay_days} d late` : '')

/** Why the trained forecast model is not in use, in plain words. The recorded wording (ml/evaluate_app_series.py) stays on the Models page; wording this does not know is shown as it is. */
export const plainFallback = (reason: string): string => {
  const wape = /WAPE ([\d.]+)% vs statistical ([\d.]+)%/.exec(reason)
  if (!wape) return reason
  const coverage = /interval coverage ([\d.]+)% outside (\d+)-(\d+)%/.exec(reason)
  return (
    `on this scenario its error was ${wape[1]}%, against ${wape[2]}% for the statistical model. It has to be clearly better to be used.` +
    (coverage
      ? ` Its forecast ranges held ${coverage[1]}% of the actual values, outside the accepted ${coverage[2]} to ${coverage[3]}%.`
      : '')
  )
}
