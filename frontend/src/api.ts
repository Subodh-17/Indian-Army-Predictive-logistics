import { useCallback, useEffect, useState } from 'react'
import type { Scenario } from './types'

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? ''
const REQUEST_TIMEOUT_MS = 25_000

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) { super(message) }
}

// Session: the browser holds an HttpOnly cookie (invisible to scripts). State-changing requests must echo this CSRF token, which the
// server returns at sign-in and from /api/auth/me. It lives in memory only.
let csrf = ''
export const setCsrf = (t: string) => { csrf = t }
let onUnauthorized: (() => void) | null = null
export const setUnauthorizedHandler = (fn: (() => void) | null) => { onUnauthorized = fn }
const PUBLIC = ['/api/auth/login', '/api/auth/session', '/api/health']

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  const controller = new AbortController()
  let timedOut = false
  const timer = window.setTimeout(() => { timedOut = true; controller.abort() }, REQUEST_TIMEOUT_MS)
  const extSignal = init?.signal
  const onExtAbort = () => controller.abort()
  if (extSignal) {
    if (extSignal.aborted) controller.abort()
    else extSignal.addEventListener('abort', onExtAbort, { once: true })
  }
  try {
    const unsafe = init?.method !== undefined && init.method !== 'GET'
    res = await fetch(BASE + path, { ...init, signal: controller.signal, credentials: 'same-origin', headers: { 'Content-Type': 'application/json', ...(unsafe && csrf ? { 'X-CSRF-Token': csrf } : {}), ...(init?.headers ?? {}) } })
  } catch {
    if (extSignal?.aborted && !timedOut) throw new ApiError(0, 'ABORTED', 'Request cancelled.')
    if (timedOut) throw new ApiError(0, 'BACKEND_TIMEOUT', 'Backend service did not respond in time (cold start or network interruption) — retry shortly.')
    throw new ApiError(0, 'BACKEND_UNREACHABLE', 'The service is unreachable. Check your connection or contact the administrator.')
  } finally {
    window.clearTimeout(timer)
    extSignal?.removeEventListener('abort', onExtAbort)
  }
  if (!res.ok) {
    let code = 'HTTP_' + res.status, msg = res.statusText
    try {
      const j = await res.json()
      const startingUp = j.status === 'degraded' && j.components?.database?.status === 'up'
      code = j.code ?? (startingUp ? 'NOT_READY' : j.status === 'degraded' ? 'DB_UNAVAILABLE' : code)
      msg = typeof j.detail === 'string' ? j.detail
        : Array.isArray(j.detail) ? j.detail.map((d: { loc?: string[]; msg?: string }) => `${(d.loc ?? []).filter(x => x !== 'body').join('.')}: ${d.msg ?? 'invalid'}`).join('; ')
        : startingUp ? 'The service is still starting up (database migrations and forecasts). Try again in a moment.'
        : j.status === 'degraded' ? 'The database is unavailable.' : JSON.stringify(j.detail ?? j)
    } catch { /* non-JSON error body (e.g. proxy 502) */ }
    if (res.status === 502 || res.status === 504) { code = 'BACKEND_UNREACHABLE'; msg = 'The service is unreachable. Check your connection or contact the administrator.' }
    if (res.status === 401 && !PUBLIC.includes(path.split('?')[0])) onUnauthorized?.()
    throw new ApiError(res.status, code, msg)
  }
  return res.json() as Promise<T>
}

export const get = <T,>(path: string, signal?: AbortSignal) => request<T>(path, signal ? { signal } : undefined)
export const post = <T,>(path: string, body?: unknown) => request<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })
export const patch = <T,>(path: string, body: unknown) => request<T>(path, { method: 'PATCH', body: JSON.stringify(body) })

export const qs = (o: Record<string, string | number | undefined | null>) => {
  const p = new URLSearchParams()
  Object.entries(o).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') p.set(k, String(v)) })
  const s = p.toString()
  return s ? '?' + s : ''
}
export const scenarioQs = (s: Scenario) => ({ demand: s.demand, weather: s.weather, road: s.road, vehicles: s.vehicles })

export interface ApiState<T> { data: T | null; error: ApiError | null; loading: boolean; reload: () => void }

/** Fetch `path` (re-fetched whenever path or `refreshKey` changes). `path === null` skips the request. */
export function useApi<T>(path: string | null, refreshKey = 0): ApiState<T> {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [loading, setLoading] = useState(path !== null)
  const [tick, setTick] = useState(0)
  useEffect(() => {
    if (path === null) { setLoading(false); return }
    const controller = new AbortController()
    let alive = true
    setLoading(true)
    get<T>(path, controller.signal)
      .then(d => { if (alive) { setData(d); setError(null) } })
      .catch(e => {
        if (!alive || (e instanceof ApiError && e.code === 'ABORTED')) return
        setError(e instanceof ApiError ? e : new ApiError(0, 'UNKNOWN', String(e)))
      })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false; controller.abort() }
  }, [path, refreshKey, tick])
  const reload = useCallback(() => setTick(t => t + 1), [])
  return { data, error, loading, reload }
}

export const DEFAULT_LOCS = ['Base_01', 'Base_02', 'Base_03', 'Base_04', 'Base_05']
export const DEFAULT_SUPS = ['Food', 'Fuel', 'Water', 'Medical', 'Maintenance', 'Engineering', 'Clothing', 'Comms', 'Spares', 'Shelter']

/** Dynamic forward-location and supply filter options from the API with safe initial defaults. */
export function useCatalog(refreshKey = 0): { locs: string[]; sups: string[] } {
  const locsApi = useApi<{ id: string; kind: string }[]>('/api/locations', refreshKey)
  const invApi = useApi<{ supply: string }[]>('/api/inventory', refreshKey)
  const locs = locsApi.data?.length
    ? locsApi.data.filter(l => l.kind === 'FORWARD').map(l => l.id)
    : DEFAULT_LOCS
  const sups = invApi.data?.length
    ? Array.from(new Set(invApi.data.map(i => i.supply)))
    : DEFAULT_SUPS
  return { locs, sups }
}
