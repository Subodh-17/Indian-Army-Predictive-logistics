import {
  createContext, Fragment, useCallback, useContext, useEffect, useRef, useState,
  type ButtonHTMLAttributes, type ReactNode, type RefObject,
} from 'react'
import { ApiError, type ApiState } from '../api'
import { statusGlyph } from '../format'
import type { Status } from '../types'

// ---- Panels (flat 1px bordered surfaces, 4px radius, 16px padding, no glows/gradients) ----
export function Panel({
  title, meta, action, footer, refreshing = false, children, className = '',
}: {
  title?: ReactNode
  meta?: ReactNode
  action?: ReactNode
  footer?: ReactNode
  refreshing?: boolean
  children: ReactNode
  className?: string
}) {
  return (
    <section className={`panel p-4 min-w-0 relative overflow-hidden ${className}`}>
      {refreshing && (
        <div className="absolute top-0 left-0 right-0 h-0.5 bg-ac/70" role="progressbar" aria-label="Refreshing data" />
      )}
      {(title || meta || action) && (
        <header className="flex flex-wrap items-center justify-between gap-2 mb-3 pb-2.5 border-b border-ln">
          <div className="min-w-0">
            {title && <h2 className="m-0 text-md font-semibold text-tx leading-tight">{title}</h2>}
            {meta && <div className="text-xs text-mu mt-0.5">{meta}</div>}
          </div>
          {action && <div className="flex items-center gap-2 shrink-0">{action}</div>}
        </header>
      )}
      {children}
      {footer && <footer className="mt-3 pt-2.5 border-t border-ln text-xs text-mu">{footer}</footer>}
    </section>
  )
}

export const Card = ({
  title, meta, action, footer, accent: _accent, children, className = '',
}: {
  title?: ReactNode; meta?: ReactNode; action?: ReactNode; footer?: ReactNode; accent?: boolean; children: ReactNode; className?: string
}) => (
  <Panel title={title} meta={meta} action={action} footer={footer} className={className}>{children}</Panel>
)

export const PageTitle = ({ children }: { children: ReactNode }) => (
  <h1 className="m-0 mb-3 text-lg font-semibold text-tx">{children}</h1>
)

export const PageHeader = ({ title, subtitle, meta, action }: { title: ReactNode; subtitle?: ReactNode; meta?: ReactNode; action?: ReactNode }) => (
  <header className="mb-3 pb-2.5 border-b border-ln flex flex-wrap items-start justify-between gap-2 min-w-0">
    <div className="min-w-0">
      <h1 className="m-0 text-lg font-semibold text-tx">{title}</h1>
      {subtitle && <p className="hidden sm:block m-0 mt-1 text-base text-soft max-w-[80ch]">{subtitle}</p>}
      {meta && <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-mu font-mono tabular-nums">{meta}</div>}
    </div>
    {action && <div className="flex flex-wrap items-center gap-2 max-w-full min-w-0">{action}</div>}
  </header>
)

// ---- Headline Metrics (capped at max 4 per page, always include unit) ----
const METRIC_ACCENT: Record<string, string> = {
  cr: 'text-cr',
  wr: 'text-wr',
  ok: 'text-ok',
  info: 'text-info',
  '': 'text-tx',
}

export function Metric({
  label, value, unit, sub, delta, tone = '',
}: {
  label: string; value: ReactNode; unit?: string; sub?: ReactNode; delta?: ReactNode; tone?: 'cr' | 'wr' | 'ok' | 'info' | ''
}) {
  return (
    <div className="panel px-3.5 py-3 min-w-0">
      <div className="text-xs text-mu font-medium">{label}</div>
      <div className="mt-1 flex items-baseline gap-1.5 flex-wrap">
        <span className={`text-num font-semibold font-mono tabular-nums ${METRIC_ACCENT[tone]}`}>{value}</span>
        {unit && <span className="text-xs text-mu font-mono">{unit}</span>}
        {delta && <span className="text-xs text-soft font-mono ml-auto">{delta}</span>}
      </div>
      {sub && <div className="text-xs text-soft mt-1">{sub}</div>}
    </div>
  )
}

export const Kpi = ({ label, value, sub, tone = '' }: { label: string; value: ReactNode; sub?: ReactNode; tone?: 'cr' | 'wr' | 'ok' | '' }) => (
  <Metric label={label} value={value} sub={sub} tone={tone} />
)
export const KpiGrid = ({ children }: { children: ReactNode }) => (
  <div className="grid gap-3 mb-4 grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">{children}</div>
)

// ---- Semantic Badges & Tags (12px minimum, text label + glyph so color is never sole signal) ----
export type BadgeTone = 'ok' | 'wr' | 'cr' | 'info' | ''
const BADGE_STYLE: Record<BadgeTone, string> = {
  ok: 'text-ok border-ok/40 bg-ok/10',
  wr: 'text-wr border-wr/40 bg-wr/10',
  cr: 'text-cr border-cr/40 bg-cr/10',
  info: 'text-info border-info/40 bg-info/10',
  '': 'text-soft border-ln bg-pn2',
}
const BADGE_GLYPH: Record<BadgeTone, string> = {
  cr: '!',
  wr: '▲',
  ok: '✓',
  info: 'i',
  '': '·',
}

export function StatusBadge({ tone = '', children, glyph }: { tone?: BadgeTone; children: ReactNode; glyph?: string }) {
  return (
    <span className={`inline-flex items-center gap-1 text-xs font-semibold tracking-[0.02em] px-2 py-0.5 border rounded whitespace-nowrap ${BADGE_STYLE[tone]}`}>
      {(glyph || tone) && <span aria-hidden="true" className="font-mono">{glyph ?? BADGE_GLYPH[tone]}</span>}
      <span>{children}</span>
    </span>
  )
}

export const Tag = ({ tone = '', children }: { tone?: BadgeTone; children: ReactNode }) => (
  <StatusBadge tone={tone}>{children}</StatusBadge>
)

export const StatusTag = ({ s }: { s: Status | string | null }) =>
  s === 'CRITICAL'
    ? <StatusBadge tone="cr" glyph={statusGlyph('CRITICAL')}>CRITICAL</StatusBadge>
    : s === 'WARNING'
      ? <StatusBadge tone="wr" glyph={statusGlyph('WARNING')}>WARNING</StatusBadge>
      : <StatusBadge tone="ok" glyph={statusGlyph('NORMAL')}>NORMAL</StatusBadge>

export const LevelTag = ({ level }: { level: string }) => (
  <StatusBadge tone={level === 'LOW' ? 'ok' : level === 'MODERATE' ? 'wr' : 'cr'}>{level}</StatusBadge>
)

// ---- Tables & Structural Helpers ----
export const Grid2 = ({ children, className = '' }: { children: ReactNode; className?: string }) => (
  <div className={`grid gap-4 mb-4 grid-cols-1 xl:grid-cols-[1.3fr_1fr] ${className}`}>{children}</div>
)
export const GridHalf = ({ children }: { children: ReactNode }) => (
  <div className="grid gap-4 mb-4 grid-cols-1 lg:grid-cols-2">{children}</div>
)

export function DataTable({
  head, label, compact = false, stickyFirstCol = false, children,
}: {
  head: ReactNode[]
  label?: string
  compact?: boolean
  stickyFirstCol?: boolean
  children: ReactNode
}) {
  return (
    <div
      className={`overflow-x-auto border border-ln rounded bg-pn ${compact ? '[&_th]:py-1.5 [&_td]:py-1.5' : ''} ${stickyFirstCol ? '[&_th:first-child]:sticky [&_th:first-child]:left-0 [&_th:first-child]:z-10 [&_th:first-child]:bg-pn2 [&_td:first-child]:sticky [&_td:first-child]:left-0 [&_td:first-child]:z-10 [&_td:first-child]:bg-pn [&_td:first-child]:border-r [&_td:first-child]:border-ln' : ''}`}
      tabIndex={0}
      role={label ? 'region' : undefined}
      aria-label={label}
    >
      <table>
        <thead>
          <tr>{head.map((h, i) => <th key={i} scope="col">{h}</th>)}</tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  )
}

export const Table = ({ head, children }: { head: ReactNode[]; children: ReactNode }) => (
  <DataTable head={head}>{children}</DataTable>
)

export const KV = ({ rows }: { rows: [string, ReactNode][] }) => (
  <dl className="grid grid-cols-[minmax(115px,auto)_minmax(0,1fr)] gap-x-4 gap-y-2 my-1 text-sm">
    {rows.map(([k, v]) => (
      <Fragment key={k}>
        <dt className="text-mu text-xs font-medium self-center">{k}</dt>
        <dd className="m-0 min-w-0 font-medium text-tx break-words [overflow-wrap:anywhere]">{v}</dd>
      </Fragment>
    ))}
  </dl>
)

export const Note = ({ children }: { children: ReactNode }) => (
  <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-mu mt-2.5 leading-relaxed">{children}</div>
)

export const Why = ({ children }: { children: ReactNode }) => (
  <div className="border-t border-ln pt-2.5 mt-2.5 text-sm text-soft leading-relaxed">{children}</div>
)

// ---- Interactive Controls (touch-safe height, forwards HTML attributes cleanly) ----
export const Btn = ({
  children, primary = false, active = false, type = 'button', className = '', ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { primary?: boolean; active?: boolean }) => (
  <button
    type={type}
    {...rest}
    className={`inline-flex items-center justify-center gap-1.5 border px-3 py-1.5 min-h-[36px] text-sm font-medium rounded cursor-pointer transition-colors duration-100 disabled:opacity-45 disabled:cursor-not-allowed select-none ${
      primary || active
        ? 'bg-ac text-onac border-ac hover:brightness-110 font-semibold'
        : 'bg-pn2 hover:bg-hov text-tx border-ln hover:border-mu'
    } ${className}`}
  >
    {children}
  </button>
)

export const SearchInput = ({
  value, onChange, placeholder = 'Filter…', label = 'Search filter', className = '', ...rest
}: Omit<React.InputHTMLAttributes<HTMLInputElement>, 'onChange' | 'value'> & {
  value: string
  onChange: (v: string) => void
  label?: string
}) => (
  <input
    type="search"
    aria-label={label}
    data-search-input="true"
    value={value}
    onChange={e => onChange(e.target.value)}
    placeholder={placeholder}
    className={`min-h-[36px] text-sm ${className}`}
    {...rest}
  />
)

// ---- State Blocks: Skeleton Loading, Delayed Loading, Waking, Error, Empty ----
export function SkeletonBlock({ rows = 3, className = '' }: { rows?: number; className?: string }) {
  return (
    <div className={className} aria-hidden="true">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className={`skeleton h-4 mb-2.5 ${i === rows - 1 ? 'w-2/3' : 'w-full'}`} />
      ))}
    </div>
  )
}

export function Loading({ what = 'data', waking = false }: { what?: string; waking?: boolean }) {
  const [showLabel, setShowLabel] = useState(false)
  useEffect(() => {
    const t = window.setTimeout(() => setShowLabel(true), 400)
    return () => window.clearTimeout(t)
  }, [])
  return (
    <div role="status" aria-label={`Loading ${what}`} className="panel p-4">
      <div className="flex items-center gap-2.5 text-sm text-mu mb-3">
        <span className="inline-block w-3.5 h-3.5 border-2 border-ac border-t-transparent rounded-full animate-spin" aria-hidden="true" />
        <span>
          {waking
            ? `Service is starting up (first load may take up to ~60 s). Loading ${what}…`
            : showLabel
              ? `Loading ${what}…`
              : `Loading ${what}`}
        </span>
      </div>
      <SkeletonBlock rows={3} />
    </div>
  )
}

export function EmptyState({ title, detail, action }: { title: string; detail?: string; action?: ReactNode }) {
  return (
    <div role="status" className="border border-ln bg-pn2/50 rounded p-4 text-sm">
      <div className="font-medium text-tx">{title}</div>
      {detail && <p className="m-0 mt-1 text-xs text-mu">{detail}</p>}
      {action && <div className="mt-3">{action}</div>}
    </div>
  )
}

export function ErrorBox({ error, onRetry }: { error: ApiError; onRetry?: () => void }) {
  const title = error.code === 'SERVICE_ASLEEP' ? 'Server asleep or rate-limited by its host'
    : error.code === 'BACKEND_UNREACHABLE' ? 'Backend unavailable'
    : error.code === 'BACKEND_TIMEOUT' ? 'Request timed out'
      : error.code === 'DB_UNAVAILABLE' ? 'Database unavailable'
        : error.code === 'NOT_READY' ? 'Service not ready'
          : error.code === 'FORBIDDEN' ? 'Not permitted'
            : error.code === 'RATE_LIMITED' ? 'Too many requests'
              : error.code === 'CONFLICT' ? 'Conflicting change'
                : error.code === 'INTERNAL_ERROR' ? 'Server error'
                  : 'Request failed'
  const hint = error.code === 'SERVICE_ASLEEP' ? 'Nothing to fix on your side. The page checks again by itself. If this lasts more than a few minutes, the administrator should look at the hosting dashboard.'
    : error.code === 'BACKEND_UNREACHABLE' ? 'Check your connection, then retry. If it persists, contact the administrator.'
    : error.code === 'BACKEND_TIMEOUT' ? 'The backend did not respond in time (it may be waking from sleep). Retry shortly.'
      : error.code === 'DB_UNAVAILABLE' || error.code === 'NOT_READY' ? 'Retry in a moment. If it persists, the administrator can check the system status and server logs.'
        : error.code === 'FORBIDDEN' ? 'Your role does not allow this action.'
          : error.code === 'CONFLICT' ? 'The data changed or already exists. Reload, check the current values, then try again.'
            : error.code === 'INTERNAL_ERROR' ? 'Retrying will not help. Report the reference above to the administrator.'
              : ''
  return (
    <div role="alert" className="border border-cr/60 bg-errbg text-errtx p-4 rounded">
      <div className="flex items-center gap-2 mb-1">
        <span className="font-semibold text-cr text-sm">{title}</span>
      </div>
      <div className="text-sm">{error.message}</div>
      {hint && <div className="text-xs text-soft mt-1.5">{hint}</div>}
      {onRetry && <div className="mt-3"><Btn onClick={onRetry}>Retry action</Btn></div>}
    </div>
  )
}

/** Render children once data exists; keep stale data visible behind a subtle bar during background refresh (spec §6). */
export function Async<T>({
  state, what, children,
}: {
  state: ApiState<T>
  what?: string
  children: (d: T) => ReactNode
}) {
  if (state.error && !state.data) return <ErrorBox error={state.error} onRetry={state.reload} />
  if (!state.data) return <Loading what={what} waking={state.waking} />
  return (
    <>
      {state.error && (
        <div className="mb-3"><ErrorBox error={state.error} onRetry={state.reload} /></div>
      )}
      {children(state.data)}
    </>
  )
}

export const CONFIDENCE_NOTE = 'Heuristic confidence index derived from historical backtest error; not a probability of forecast correctness.'

export function InfoTip({ text, label = 'More information' }: { text: string; label?: string }) {
  return (
    <span className="relative inline-block group align-middle ml-1.5 font-sans font-normal">
      <span
        tabIndex={0}
        role="img"
        aria-label={`${label}: ${text}`}
        data-testid="info-tip"
        className="inline-flex items-center justify-center w-4 h-4 border border-mu/70 text-mu rounded-full text-xs font-mono leading-none cursor-help hover:border-ac hover:text-ac"
      >
        i
      </span>
      <span
        role="tooltip"
        className="hidden group-hover:block group-focus-within:block absolute z-[1100] left-0 top-full mt-1.5 w-64 max-w-[calc(100vw-3rem)] border border-ac bg-pn text-tx text-xs leading-snug p-2.5 rounded"
      >
        {text}
      </span>
    </span>
  )
}

const CONF_TONE = { ok: 'text-ok', wr: 'text-wr', cr: 'text-cr' }
export function ConfidenceIndex({ value, label, level, className = '' }: { value: number; label: string; level: 'ok' | 'wr' | 'cr'; className?: string }) {
  return (
    <span className={className}>
      <span className={CONF_TONE[level]} data-testid="confidence-index">Confidence Index: {value}/100 — {label}</span>
      <InfoTip text={CONFIDENCE_NOTE} label="About the confidence index" />
    </span>
  )
}

export const act = (fn: () => void) => ({
  onClick: fn,
  tabIndex: 0,
  onKeyDown: (e: { key: string; preventDefault: () => void }) => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fn() }
  },
})

// ---- Modal behaviour shared by every dialog: focus moves in, Tab stays in, Escape closes, focus returns to the opener ----
export function useModal(box: RefObject<HTMLElement>, onClose: () => void, active = true) {
  const close = useRef(onClose)
  close.current = onClose
  useEffect(() => {
    if (!active) return
    const opener = document.activeElement
    const stops = () => Array.from(box.current?.querySelectorAll<HTMLElement>('a[href], button, input, select, textarea, [tabindex="0"]') ?? [])
      .filter(e => !(e as HTMLButtonElement).disabled && e.offsetParent !== null)
    if (!box.current?.contains(document.activeElement)) (box.current?.querySelector<HTMLElement>('input') ?? stops()[0])?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { close.current(); return }
      if (e.key !== 'Tab') return
      const s = stops(), first = s[0], last = s[s.length - 1], inside = box.current?.contains(document.activeElement)
      if (!first) return
      if (e.shiftKey && (!inside || document.activeElement === first)) { e.preventDefault(); last.focus() }
      else if (!e.shiftKey && (!inside || document.activeElement === last)) { e.preventDefault(); first.focus() }
    }
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('keydown', onKey)
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus()
    }
  }, [active, box])
}

// ---- Destructive Confirmation Dialog (F-04: typed confirmation + focus management + Escape cancel) ----
export function ConfirmDialog({ title, consequence, phrase, confirmLabel, busy = false, onConfirm, onCancel }: {
  title: string; consequence: ReactNode; phrase: string; confirmLabel: string; busy?: boolean; onConfirm: () => void; onCancel: () => void
}) {
  const [typed, setTyped] = useState('')
  const box = useRef<HTMLFormElement>(null)
  useModal(box, onCancel)
  const ok = typed.trim() === phrase
  return (
    <div className="fixed inset-0 z-[2000] bg-black/65 flex items-center justify-center p-4" onMouseDown={e => { if (e.target === e.currentTarget) onCancel() }}>
      <form
        ref={box}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-title"
        aria-describedby="confirm-desc"
        data-testid="confirm-dialog"
        onSubmit={e => { e.preventDefault(); if (ok && !busy) onConfirm() }}
        className="panel border-cr/70 p-5 w-full max-w-md"
      >
        <h2 id="confirm-title" className="m-0 text-md font-semibold text-tx mb-2">{title}</h2>
        <div id="confirm-desc" className="text-base text-soft leading-relaxed mb-4">{consequence}</div>
        <label htmlFor="confirm-input" className="block text-sm text-mu mb-1.5">
          Type <b className="font-mono text-tx">{phrase}</b> to confirm
        </label>
        <input
          id="confirm-input"
          type="text"
          autoComplete="off"
          spellCheck={false}
          value={typed}
          onChange={e => setTyped(e.target.value)}
          className="w-full mb-4"
          data-testid="confirm-input"
        />
        <div className="flex justify-end gap-2">
          <Btn onClick={onCancel} data-testid="confirm-cancel">Cancel</Btn>
          <Btn type="submit" primary disabled={!ok || busy} data-testid="confirm-submit">{confirmLabel}</Btn>
        </div>
      </form>
    </div>
  )
}

// ---- Toast Notifications (W-7 standard component) ----
export interface ToastMessage { id: number; tone: BadgeTone; text: string }
interface ToastCtx { push: (text: string, tone?: BadgeTone) => void }
const ToastContext = createContext<ToastCtx>({ push: () => {} })
export const useToast = () => useContext(ToastContext)

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastMessage[]>([])
  const seq = useRef(0)
  const push = useCallback((text: string, tone: BadgeTone = 'ok') => {
    const id = ++seq.current
    setItems(prev => [...prev.slice(-2), { id, tone, text }])
    window.setTimeout(() => setItems(prev => prev.filter(x => x.id !== id)), 5000)
  }, [])
  return (
    <ToastContext.Provider value={{ push }}>
      {children}
      {items.length > 0 && (
        <div className="fixed bottom-16 md:bottom-4 right-4 z-[1800] flex flex-col gap-2 max-w-sm pointer-events-none" aria-live="polite">
          {items.map(t => (
            <div key={t.id} role="status" className="panel px-3.5 py-2.5 text-sm flex items-center gap-2 pointer-events-auto border-ln">
              <StatusBadge tone={t.tone}>{t.tone === 'cr' ? 'ERROR' : t.tone === 'wr' ? 'NOTICE' : 'DONE'}</StatusBadge>
              <span className="text-tx">{t.text}</span>
              <button
                type="button"
                aria-label="Dismiss notification"
                onClick={() => setItems(prev => prev.filter(x => x.id !== t.id))}
                className="ml-auto text-mu hover:text-tx text-xs px-1.5 py-0.5 cursor-pointer"
              >
                ✕
              </button>
            </div>
          ))}
        </div>
      )}
    </ToastContext.Provider>
  )
}

// ---- Meters: a thin bar on a quiet track. The number is always written next to it, so the bar never carries meaning alone. ----
const FILL: Record<BadgeTone, string> = { ok: 'bg-ok', wr: 'bg-wrf', cr: 'bg-cr', info: 'bg-info', '': 'bg-ac' }
export function Meter({ pct, tone = '', mark, className = '' }: { pct: number; tone?: BadgeTone; mark?: number; className?: string }) {
  return (
    <span aria-hidden="true" className={`relative block h-1.5 rounded bg-bar ${className}`}>
      <i className={`absolute inset-y-0 left-0 rounded ${FILL[tone]}`} style={{ width: `${pct}%` }} />
      {mark !== undefined && <i className="absolute -inset-y-1 w-0.5 bg-tx" style={{ left: `calc(${mark}% - 1px)` }} />}
    </span>
  )
}
