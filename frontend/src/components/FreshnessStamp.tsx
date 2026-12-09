import { forecastAgeDays, utcDate } from '../format'
import { StatusBadge } from './ui'

export const STALE_THRESHOLD_DAYS = 7

/** Freshness stamp with explicit UTC dates and a visible STALE indicator when forecasts exceed 7 days (spec §3.5 / AC-8). */
export function FreshnessStamp({
  historyThrough,
  forecastsGeneratedAt,
  compact = false,
}: {
  historyThrough?: string | null
  forecastsGeneratedAt?: string | null
  compact?: boolean
}) {
  const age = forecastAgeDays(forecastsGeneratedAt)
  const stale = age !== null && age > STALE_THRESHOLD_DAYS
  const shortText = `Forecasts ${age !== null ? `${age} d ago` : 'unknown'}`
  const fullText = `Data through ${historyThrough ? utcDate(historyThrough) : 'unknown'} · Forecasts ${forecastsGeneratedAt ? utcDate(forecastsGeneratedAt) : 'unknown'}${age !== null ? ` (${age} d ago)` : ''}`
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5 text-xs font-mono tabular-nums max-w-full" data-testid="freshness-stamp">
      <span className={stale ? 'text-wr' : 'text-mu'}>
        {compact ? shortText : (
          <>
            <span className="sm:hidden">{shortText}</span>
            <span className="hidden sm:inline">{fullText}</span>
          </>
        )}
      </span>
      {stale && <StatusBadge tone="wr" glyph="◷">STALE</StatusBadge>}
    </span>
  )
}
