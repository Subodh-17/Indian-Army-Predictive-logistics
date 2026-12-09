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
const { shouldUseLegacyDashboardFallback } = require(path.join(cacheDir, 'dashboardFallback.js'))

test('shouldUseLegacyDashboardFallback activates strictly on HTTP 404', () => {
  assert.equal(shouldUseLegacyDashboardFallback({ status: 404 }), true)
  assert.equal(shouldUseLegacyDashboardFallback({ status: 404, code: 'HTTP_404' }), true)
  assert.equal(shouldUseLegacyDashboardFallback({ status: 404, code: 'NOT_FOUND' }), true)
})

test('shouldUseLegacyDashboardFallback refuses 401, 403, 5xx, timeout, network, and empty errors', () => {
  for (const status of [0, 400, 401, 403, 408, 429, 500, 502, 503, 504]) {
    assert.equal(shouldUseLegacyDashboardFallback({ status }), false, `status ${status}`)
  }
  assert.equal(shouldUseLegacyDashboardFallback(null), false)
  assert.equal(shouldUseLegacyDashboardFallback(undefined), false)
  assert.equal(shouldUseLegacyDashboardFallback({}), false)
})
