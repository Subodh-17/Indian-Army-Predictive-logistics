import { evaluateFreshness, utcDate } from '../format'
import { StatusBadge } from './ui'

export const STALE_THRESHOLD_DAYS = 7

/** Shows explicit UTC dates. When `referenceNow` is supplied (fixed fictional scenario clock), freshness is measured against it instead of wall-clock time. */
export function FreshnessStamp({
  historyThrough,
  forecastsGeneratedAt,
  referenceNow,
}: {
  historyThrough?: string | null
  forecastsGeneratedAt?: string | null
  referenceNow?: string | null
}) {
  const { age, stale, isFixedScenario } = evaluateFreshness(forecastsGeneratedAt, referenceNow, STALE_THRESHOLD_DAYS)
  const ageSuffix = stale ? ` (${age} d ${isFixedScenario ? 'behind scenario clock' : 'ago'})` : isFixedScenario ? ' (fixed scenario clock)' : ''
  const text = `Scenario data through ${historyThrough ? utcDate(historyThrough) : 'unknown'} · forecasts computed ${forecastsGeneratedAt ? utcDate(forecastsGeneratedAt) : 'unknown'}${ageSuffix}`
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5 text-xs tabular-nums max-w-full" data-testid="freshness-stamp">
      <span className={stale ? 'text-wr' : 'text-mu'}>
        {text}
      </span>
      {stale && <StatusBadge tone="wr" glyph="◷">STALE</StatusBadge>}
    </span>
  )
}
