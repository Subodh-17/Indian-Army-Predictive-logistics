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
const { viewportAction } = require(path.join(cacheDir, 'mapViewport.js'))

const sz = (width, height) => ({ width, height })

test('a map created hidden is re-measured and re-fitted when it becomes visible', () => {
  // Mobile dashboard: map mounted inside display:none, then "Preview map" is tapped.
  assert.equal(viewportAction(sz(0, 0), sz(316, 358)), 'remeasure-and-fit')
  assert.equal(viewportAction(sz(316, 0), sz(316, 358)), 'remeasure-and-fit')
})

test('a resize of a visible map re-measures without re-fitting; hiding or no change does nothing', () => {
  assert.equal(viewportAction(sz(316, 358), sz(700, 360)), 'remeasure')
  assert.equal(viewportAction(sz(316, 358), sz(0, 0)), 'none')
  assert.equal(viewportAction(sz(316, 358), sz(316, 358)), 'none')
  assert.equal(viewportAction(sz(0, 0), sz(0, 0)), 'none')
})
