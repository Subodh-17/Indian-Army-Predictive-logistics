import { forecastAgeDays, utcDate } from '../format'
import { StatusBadge } from './ui'

export const STALE_THRESHOLD_DAYS = 7

/** What the figures are based on: explicit UTC dates (the scenario has its own clock, so no "days ago") and a visible STALE indicator when forecasts exceed 7 days (spec §3.5 / AC-8). */
export function FreshnessStamp({
  historyThrough,
  forecastsGeneratedAt,
}: {
  historyThrough?: string | null
  forecastsGeneratedAt?: string | null
}) {
  const age = forecastAgeDays(forecastsGeneratedAt)
  const stale = age !== null && age > STALE_THRESHOLD_DAYS
  const text = `Scenario data through ${historyThrough ? utcDate(historyThrough) : 'unknown'} · forecasts computed ${forecastsGeneratedAt ? utcDate(forecastsGeneratedAt) : 'unknown'}${stale ? ` (${age} d ago)` : ''}`
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5 text-xs tabular-nums max-w-full" data-testid="freshness-stamp">
      <span className={stale ? 'text-wr' : 'text-mu'}>
        {text}
      </span>
      {stale && <StatusBadge tone="wr" glyph="◷">STALE</StatusBadge>}
    </span>
  )
}
