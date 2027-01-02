import { describeFreshness } from '../format'
import { StatusBadge } from './ui'

/** What the figures are based on, with a visible STALE indicator when the forecasts are more than 7 real days old. */
export function FreshnessStamp(props: Parameters<typeof describeFreshness>[0]) {
  const { text, stale } = describeFreshness(props)
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5 text-xs tabular-nums max-w-full" data-testid="freshness-stamp">
      <span className={stale ? 'text-wr' : 'text-mu'}>{text}</span>
      {stale && (
        <StatusBadge tone="wr" glyph="◷">
          Stale
        </StatusBadge>
      )}
    </span>
  )
}
