import { useCallback, useEffect, useState, useSyncExternalStore } from 'react'
import { SessionResponseCache } from './apiCache'
import { ASLEEP_MESSAGE, hostErrorCode, isBackendErrorBody } from './serviceStatus'
import type { Scenario } from './types'

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? ''
const REQUEST_TIMEOUT_MS = 25_000
const WAKE_TIMEOUT_MS = 75_000 // the host may hold the first request until a sleeping server has started
const HEALTH = '/api/health'
const SLOW_HINT_MS = 3_000
const MAX_CACHE_ENTRIES = 40

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message)
  }
}

// Session: the browser holds an HttpOnly cookie (invisible to scripts). State-changing requests must echo this CSRF token, which the
// server returns at sign-in and from /api/auth/session. It lives in memory only.
let csrf = ''
export const setCsrf = (t: string) => {
  csrf = t
}
let onUnauthorized: (() => void) | null = null
export const setUnauthorizedHandler = (fn: (() => void) | null) => {
  onUnauthorized = fn
}
const PUBLIC = ['/api/auth/login', '/api/auth/session', '/api/health']

// Bounded in-memory SWR response cache keyed by GET path (cleared on any mutation or auth change).
const responseCache = new SessionResponseCache(MAX_CACHE_ENTRIES)
export const invalidateApiCache = () => {
  responseCache.invalidate()
}
export const resetApiSessionCache = () => {
  responseCache.resetSession()
}

// The host limits how often a sleeping server may be asked, and counts every request. So only the health check asks: reads wait for
// its first answer, and are not sent at all while it says the server is away.
let answered = false
let away: ApiError | null = null
let release = () => {}
const firstAnswer = new Promise<void>((r) => {
  release = r
})
const AWAY = ['SERVICE_ASLEEP', 'BACKEND_UNREACHABLE', 'BACKEND_TIMEOUT']

async function request<T>(path: string, init?: RequestInit, read?: (r: Response) => Promise<unknown>): Promise<T> {
  if (path !== HEALTH) {
    if (init?.method === undefined) {
      if (!answered) await firstAnswer
      if (away) throw away
    }
    return send<T>(path, init, read)
  }
  try {
    const health = await send<T>(path, init, read)
    away = null
    return health
  } catch (e) {
    away = e instanceof ApiError && AWAY.includes(e.code) ? e : null
    throw e
  } finally {
    answered = true
    release()
  }
}

async function send<T>(path: string, init?: RequestInit, read: (r: Response) => Promise<unknown> = (r) => r.json()): Promise<T> {
  let res: Response
  const controller = new AbortController()
  let timedOut = false
  const timer = window.setTimeout(
    () => {
      timedOut = true
      controller.abort()
    },
    path === HEALTH && (!answered || away) ? WAKE_TIMEOUT_MS : REQUEST_TIMEOUT_MS
  )
  const extSignal = init?.signal
  const onExtAbort = () => controller.abort()
  if (extSignal) {
    if (extSignal.aborted) controller.abort()
    else extSignal.addEventListener('abort', onExtAbort, { once: true })
  }
  try {
    const unsafe = init?.method !== undefined && init.method !== 'GET'
    res = await fetch(BASE + path, {
      ...init,
      signal: controller.signal,
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        ...(unsafe && csrf ? { 'X-CSRF-Token': csrf } : {}),
        ...(init?.headers ?? {}),
      },
    })
  } catch {
    if (extSignal?.aborted && !timedOut) throw new ApiError(0, 'ABORTED', 'Request cancelled.')
    if (timedOut)
      throw new ApiError(
        0,
        'BACKEND_TIMEOUT',
        'Backend service did not respond in time (cold start or network interruption) — retry shortly.'
      )
    throw new ApiError(0, 'BACKEND_UNREACHABLE', 'The service is unreachable. Check your connection or contact the administrator.')
  } finally {
    window.clearTimeout(timer)
    extSignal?.removeEventListener('abort', onExtAbort)
  }
  if (!res.ok) {
    let code = 'HTTP_' + res.status,
      msg = `The service answered with HTTP ${res.status}.`,
      isApiAnswer = false
    try {
      const j = await res.json()
      isApiAnswer = isBackendErrorBody(j)
      if (isApiAnswer) {
        const startingUp = j.status === 'degraded' && j.components?.database?.status === 'up'
        code = j.code ?? (startingUp ? 'NOT_READY' : j.status === 'degraded' ? 'DB_UNAVAILABLE' : code)
        msg =
          typeof j.detail === 'string'
            ? j.detail
            : Array.isArray(j.detail)
            ? j.detail
                .map(
                  (d: { loc?: string[]; msg?: string }) => `${(d.loc ?? []).filter((x) => x !== 'body').join('.')}: ${d.msg ?? 'invalid'}`
                )
                .join('; ')
            : startingUp
            ? 'The service is still starting up (database migrations and forecasts). Try again in a moment.'
            : j.status === 'degraded'
            ? 'The database is unavailable.'
            : JSON.stringify(j.detail ?? j)
      }
    } catch {
      /* non-JSON error body: written by the host or proxy, not by our API */
    }
    const hostCode = hostErrorCode(res.status, isApiAnswer, res.headers.get('x-render-routing'))
    if (hostCode) {
      code = hostCode
      msg =
        hostCode === 'SERVICE_ASLEEP' ? ASLEEP_MESSAGE : 'The service is unreachable. Check your connection or contact the administrator.'
    }
    if (res.status === 401 && !PUBLIC.includes(path.split('?')[0])) {
      resetApiSessionCache()
      onUnauthorized?.()
    }
    throw new ApiError(res.status, code, msg)
  }
  return read(res) as Promise<T>
}

export const get = <T>(path: string, signal?: AbortSignal) => request<T>(path, signal ? { signal } : undefined)
/** Fetch a file from the API and hand it to the browser as a download. */
export async function download(path: string, filename: string): Promise<void> {
  const url = URL.createObjectURL(await request<Blob>(path, undefined, (r) => r.blob()))
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000)
}
async function mutate<T>(path: string, method: 'POST' | 'PATCH', body?: unknown): Promise<T> {
  invalidateApiCache()
  try {
    return await request<T>(path, {
      method,
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } finally {
    invalidateApiCache()
  }
}
export const post = <T>(path: string, body?: unknown) => mutate<T>(path, 'POST', body)
export const patch = <T>(path: string, body: unknown) => mutate<T>(path, 'PATCH', body)

export const qs = (o: Record<string, string | number | undefined | null>) => {
  const p = new URLSearchParams()
  Object.entries(o).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') p.set(k, String(v))
  })
  const s = p.toString()
  return s ? '?' + s : ''
}
export const scenarioQs = (s: Scenario) => ({
  demand: s.demand,
  weather: s.weather,
  road: s.road,
  vehicles: s.vehicles,
  closed_routes: s.closed_routes?.join(','),
  closed_depots: s.closed_depots?.join(','),
  delay_days: s.delay_days || undefined,
})

export interface ApiState<T> {
  data: T | null
  error: ApiError | null
  loading: boolean
  waking: boolean
  lastOkAt: number | null
  reload: () => void
}

// Requests in flight from useApi, so the shell can show one progress bar for every page.
let inFlight = 0
const flightListeners = new Set<() => void>()
const track = (d: 1 | -1) => {
  inFlight += d
  flightListeners.forEach((f) => f())
}
const subscribeFlight = (f: () => void) => {
  flightListeners.add(f)
  return () => {
    flightListeners.delete(f)
  }
}
export const useIsFetching = () => useSyncExternalStore(subscribeFlight, () => inFlight > 0)

/** Fetch `path` with bounded in-memory SWR caching + >3s waking indicator (spec §6).
 *  Data and errors are kept with the path they answer, so after a change of selection the old answer is never returned for the new path. */
export function useApi<T>(path: string | null, refreshKey = 0): ApiState<T> {
  const cached = path ? responseCache.get<T>(path) : undefined
  const [answer, setAnswer] = useState<{ path: string; data: T; at: number } | null>(null)
  const [failure, setFailure] = useState<{ path: string; error: ApiError } | null>(null)
  const [loading, setLoading] = useState(path !== null)
  const [waking, setWaking] = useState(false)
  const [tick, setTick] = useState(0)

  useEffect(() => {
    if (path === null) {
      setLoading(false)
      setWaking(false)
      return
    }
    const existing = tick === 0 ? responseCache.get(path) : undefined // a refresh clears the cache, so a hit is never older than the last change
    if (existing) setAnswer({ path, data: existing.data as T, at: existing.storedAt })
    const controller = new AbortController()
    const requestGen = responseCache.currentGeneration()
    let alive = true
    setLoading(true)
    setWaking(false)
    track(1)
    const wakeTimer = window.setTimeout(() => {
      if (alive) setWaking(true)
    }, SLOW_HINT_MS)
    get<T>(path, controller.signal)
      .then((d) => {
        if (!alive) return
        const now = Date.now()
        if (!responseCache.set(path, d, now, requestGen)) {
          // Cache was invalidated or auth session changed mid-flight; re-fetch under the new generation.
          setTick((t) => t + 1)
          return
        }
        setAnswer({ path, data: d, at: now })
        setFailure(null)
      })
      .catch((e) => {
        if (!alive || (e instanceof ApiError && e.code === 'ABORTED')) return
        setFailure({ path, error: e instanceof ApiError ? e : new ApiError(0, 'UNKNOWN', String(e)) })
      })
      .finally(() => {
        window.clearTimeout(wakeTimer)
        track(-1)
        if (alive) {
          setLoading(false)
          setWaking(false)
        }
      })
    return () => {
      alive = false
      window.clearTimeout(wakeTimer)
      controller.abort()
    }
  }, [path, refreshKey, tick])

  const reload = useCallback(() => setTick((t) => t + 1), [])
  const own = answer?.path === path ? answer : null
  const error = failure?.path === path ? failure.error : null
  const data = own ? own.data : cached?.data ?? null
  return {
    data,
    error,
    loading: loading || (path !== null && !own && !error),
    waking,
    lastOkAt: own ? own.at : cached?.storedAt ?? null,
    reload,
  }
}

export const DEFAULT_LOCS = ['Base_01', 'Base_02', 'Base_03', 'Base_04', 'Base_05']
export const DEFAULT_SUPS = ['Food', 'Fuel', 'Water', 'Medical', 'Maintenance', 'Engineering', 'Clothing', 'Comms', 'Spares', 'Shelter']

/** Dynamic forward-location and supply filter options from the API with safe initial defaults. */
export function useCatalog(refreshKey = 0): { locs: string[]; sups: string[] } {
  const locsApi = useApi<{ id: string; kind: string }[]>('/api/locations', refreshKey)
  const invApi = useApi<{ supply: string }[]>('/api/inventory', refreshKey)
  const locs = locsApi.data?.length ? locsApi.data.filter((l) => l.kind === 'FORWARD').map((l) => l.id) : DEFAULT_LOCS
  const sups = invApi.data?.length ? Array.from(new Set(invApi.data.map((i) => i.supply))) : DEFAULT_SUPS
  return { locs, sups }
}
