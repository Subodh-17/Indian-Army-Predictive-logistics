import assert from 'node:assert/strict'
import fs from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const cacheDir = path.resolve(__dirname, '../node_modules/.cache/unit-tests')
fs.mkdirSync(cacheDir, { recursive: true })
const pkgFile = path.join(cacheDir, 'package.json')
if (!fs.existsSync(pkgFile)) fs.writeFileSync(pkgFile, JSON.stringify({ type: 'commonjs' }))

const require = createRequire(import.meta.url)
const { describeService, hostErrorCode, isBackendErrorBody, WAKE_URL } = require(path.join(cacheDir, 'serviceStatus.js'))

const healthy = { status: 'ok', database: { connected: true }, components: { forecast_model: { status: 'statistical_selected' } } }

test('only answers that did not come from our API (or carry host routing headers) are blamed on the host', () => {
  assert.equal(hostErrorCode(429, false), 'SERVICE_ASLEEP')
  assert.equal(hostErrorCode(429, true, 'hibernate-rate-limited'), 'SERVICE_ASLEEP')
  assert.equal(hostErrorCode(503, true, 'hibernate-rate-limited'), 'SERVICE_ASLEEP')
  for (const s of [502, 503, 504]) assert.equal(hostErrorCode(s, false), 'BACKEND_UNREACHABLE')
  for (const s of [401, 403, 404, 429, 500, 502, 503]) assert.equal(hostErrorCode(s, true), null, `API ${s}`)
  for (const s of [400, 401, 403, 404, 500]) assert.equal(hostErrorCode(s, false), null, `host ${s}`)
  // R-04: JSON bodies without this API's contract are treated as host/proxy errors
  assert.equal(isBackendErrorBody({ error: 'rate_limit', message: 'Too many requests' }), false)
  assert.equal(isBackendErrorBody(null), false)
  assert.equal(isBackendErrorBody([]), false)
  assert.equal(isBackendErrorBody({ code: 'RATE_LIMITED', detail: 'Too many requests' }), true)
  assert.equal(isBackendErrorBody({ status: 'degraded', components: {} }), true)
  assert.equal(isBackendErrorBody({ code: 'VALIDATION_ERROR', detail: [{ loc: ['body'], msg: 'bad' }] }), true)
  // problem+json (RFC 9457) and host JSON with only one of the two keys
  assert.equal(isBackendErrorBody({ type: 'about:blank', title: 'Bad gateway', status: 502, detail: 'Origin down' }), false)
  assert.equal(isBackendErrorBody({ code: 'UPSTREAM_TIMEOUT', message: 'x' }), false)
  assert.equal(isBackendErrorBody({ code: 502, detail: 'x' }), false)
})

test('the database is reported down only when the API says so', () => {
  assert.equal(describeService({ status: 503, code: 'DB_UNAVAILABLE' }, null).database, 'down')
  for (const code of [
    'SERVICE_ASLEEP',
    'BACKEND_TIMEOUT',
    'BACKEND_UNREACHABLE',
    'RATE_LIMITED',
    'INTERNAL_ERROR',
    'HTTP_500',
    'HTTP_429',
  ]) {
    const s = describeService({ status: 500, code }, null)
    assert.equal(s.database, 'unknown', code)
    assert.doesNotMatch(s.label, /DATABASE/, code)
    assert.doesNotMatch(s.message, /database is not responding/i, code)
  }
})

test('every failure has its own label and a banner; a healthy service has none', () => {
  const codes = ['SERVICE_ASLEEP', 'BACKEND_TIMEOUT', 'NOT_READY', 'RATE_LIMITED', 'DB_UNAVAILABLE', 'BACKEND_UNREACHABLE', 'HTTP_500']
  const labels = codes.map((code) => describeService({ status: 500, code }, healthy).label)
  assert.equal(new Set(labels).size, codes.length)
  assert.match(describeService({ status: 500, code: 'HTTP_500' }, null).message, /HTTP 500/)
  assert.deepEqual(describeService(null, healthy), { label: 'ONLINE', tone: 'ok', database: 'up', message: null })
  assert.equal(describeService(null, null).label, 'CONNECTING')
  assert.equal(
    describeService(null, { ...healthy, components: { forecast_model: { status: 'fallback_to_statistical' } } }).label,
    'FALLBACK MODEL'
  )
})

test('the wake link opens the server that the website forwards to, and only the asleep message mentions it', () => {
  const { rewrites } = JSON.parse(fs.readFileSync(path.resolve(__dirname, '../vercel.json'), 'utf8'))
  assert.equal(WAKE_URL, rewrites.find((r) => r.source === '/api/:path*').destination.replace(':path*', 'health'))
  assert.match(describeService({ status: 429, code: 'SERVICE_ASLEEP' }, null).message, /Wake the server/)
  for (const code of ['BACKEND_TIMEOUT', 'BACKEND_UNREACHABLE', 'RATE_LIMITED', 'DB_UNAVAILABLE'])
    assert.doesNotMatch(describeService({ status: 503, code }, null).message, /Wake the server/, code)
})
