/**
 * Visibility-aware polling with back-off (audit finding F-17).
 *
 * - Hidden tab: no requests at all (the pending timer is cancelled).
 * - Tab becomes visible: poll immediately, then resume the fast interval.
 * - After a failure, retry after `baseMs`, then every `wakeMs`: the poll is also what wakes a sleeping server, and the host may refuse the first tries.
 * - After `wakeTries` failures it is not just asleep: slow down to `slowMs`.
 * - After `stableAfter` consecutive identical results, slow down to `slowMs`; any change returns to `baseMs`.
 * Timers and visibility are injected so the scheduling logic is unit-tested without a browser.
 */
export const POLL = { baseMs: 10_000, slowMs: 60_000, stableAfter: 3, wakeMs: 20_000, wakeTries: 12 } as const

export const nextDelay = (unchangedCount: number, failures = 0): number =>
  failures > POLL.wakeTries
    ? POLL.slowMs
    : failures > 1
    ? POLL.wakeMs
    : failures === 1
    ? POLL.baseMs
    : unchangedCount >= POLL.stableAfter
    ? POLL.slowMs
    : POLL.baseMs

export interface PollerDeps {
  isHidden(): boolean
  setTimer(fn: () => void, ms: number): unknown
  clearTimer(id: unknown): void
}

/** `run` performs one poll and resolves to a signature of the result, or null on failure (never rejects). */
export function createPoller(run: () => Promise<string | null>, deps: PollerDeps) {
  let timer: unknown = null
  let stopped = false
  let inFlight = false
  let last: string | null = null
  let unchanged = 0
  let failures = 0

  const cancel = () => {
    if (timer !== null) {
      deps.clearTimer(timer)
      timer = null
    }
  }
  const schedule = (ms: number) => {
    cancel()
    timer = deps.setTimer(() => {
      timer = null
      void tick()
    }, ms)
  }

  async function tick() {
    if (stopped || inFlight || deps.isHidden()) return
    inFlight = true
    let sig: string | null = null
    try {
      sig = await run()
    } catch {
      sig = null
    } finally {
      inFlight = false
    }
    if (stopped) return
    failures = sig === null ? failures + 1 : 0
    if (sig !== null && sig === last) unchanged++
    else {
      unchanged = 0
      last = sig
    }
    if (!deps.isHidden()) schedule(nextDelay(unchanged, failures))
  }

  return {
    start() {
      void tick()
    },
    /** Call from a `visibilitychange` listener, or to check again now. */
    visibilityChanged() {
      if (stopped) return
      cancel()
      if (!deps.isHidden()) {
        unchanged = 0
        void tick()
      }
    },
    stop() {
      stopped = true
      cancel()
    },
  }
}

/** Signature of a /api/health response: only the fields the header shows, so unrelated changes do not reset the back-off. */
export function healthSignature(
  h: { status?: string; database?: { connected?: boolean }; components?: Record<string, { status?: string }> } | null
): string | null {
  if (!h) return null
  const comps = Object.entries(h.components ?? {})
    .map(([k, v]) => `${k}=${v?.status ?? ''}`)
    .sort()
    .join(',')
  return `${h.status ?? ''}|${h.database?.connected ? 1 : 0}|${comps}`
}
