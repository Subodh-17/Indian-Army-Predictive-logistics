// Pure rules that turn a failed request or a health answer into one honest description of the service.
// The cause matters: "the host is not waking the server" and "the database is down" need different people to act.
import type { Health } from './types'

export interface Failure {
  status: number
  code: string
}
export interface ServiceStatus {
  label: string
  tone: 'ok' | 'wr' | 'cr' | ''
  database: 'up' | 'down' | 'unknown'
  message: string | null // banner text; null when nothing needs saying
}

/** True only when a parsed JSON error body matches this API's own error contract (not an edge/host JSON payload). */
export function isBackendErrorBody(body: unknown): boolean {
  if (!body || typeof body !== 'object' || Array.isArray(body)) return false
  const b = body as Record<string, unknown>
  // _error() in backend/app/main.py always writes both keys; host JSON (problem+json, gateway errors) has at most one of them.
  return b.status === 'degraded' || (typeof b.code === 'string' && 'detail' in b)
}

/** Error codes for answers that originated from the host/proxy rather than our API (including JSON host errors and Render routing headers). */
export function hostErrorCode(status: number, isApiAnswer: boolean, routingHeader?: string | null): string | null {
  const routing = (routingHeader ?? '').toLowerCase()
  if ((status === 429 || status === 503) && (routing.includes('hibernate') || routing.includes('rate-limit'))) {
    return 'SERVICE_ASLEEP'
  }
  if (isApiAnswer) return null
  if (status === 429) return 'SERVICE_ASLEEP'
  if (status === 502 || status === 503 || status === 504) return 'BACKEND_UNREACHABLE'
  return null
}

export const ASLEEP_MESSAGE =
  'The hosting platform is holding requests back while the server sleeps or is rate-limited. The database has not reported a fault.'

// The host sometimes refuses to wake the server for requests forwarded by the website, but wakes it when its own address is opened.
// Must stay the /api destination in vercel.json (checked by a unit test).
export const WAKE_URL = 'https://predictive-logistics-sih-26251.onrender.com/api/health'
export const WAKE_HINT =
  'If this lasts, choose "Wake the server". It opens the server\'s own address in a new tab. The host may show a security check first, and the server can take about a minute to answer. Then come back to this tab.'

const AUTO = ' This page checks again by itself and reloads when the service answers.'

export function describeService(error: Failure | null, health: Health | null): ServiceStatus {
  if (error) {
    const s = (
      label: string,
      message: string,
      tone: 'wr' | 'cr' = 'cr',
      database: ServiceStatus['database'] = 'unknown'
    ): ServiceStatus => ({ label, tone, database, message: message + AUTO })
    switch (error.code) {
      case 'SERVICE_ASLEEP':
        return s('SERVER ASLEEP', `${ASLEEP_MESSAGE} ${WAKE_HINT}`, 'wr')
      case 'BACKEND_TIMEOUT':
        return s('WAKING UP', 'The server has not answered yet. A sleeping server can take about a minute to start.', 'wr')
      case 'NOT_READY':
        return s('STARTING', 'The service is starting up (database migrations and forecasts).', 'wr', 'up')
      case 'RATE_LIMITED':
        return s('BUSY', 'Too many requests were sent from this address in the last minute.', 'wr')
      case 'DB_UNAVAILABLE':
        return s('DATABASE DOWN', 'The database is not responding. Figures on screen may be out of date.', 'cr', 'down')
      case 'BACKEND_UNREACHABLE':
        return s('UNREACHABLE', 'The service cannot be reached. Figures on screen may be out of date.')
      default:
        return s(
          'SERVICE ERROR',
          `The service answered with an error (${
            error.status ? `HTTP ${error.status}` : error.code
          }). Figures on screen may be out of date.`
        )
    }
  }
  if (!health) return { label: 'CONNECTING', tone: '', database: 'unknown', message: null }
  if (health.components?.forecast_model?.status === 'fallback_to_statistical')
    return { label: 'FALLBACK MODEL', tone: 'wr', database: 'up', message: null }
  return { label: 'ONLINE', tone: 'ok', database: health.database.connected ? 'up' : 'down', message: null }
}
