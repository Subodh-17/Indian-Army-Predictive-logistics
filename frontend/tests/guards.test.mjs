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
const { checkApiBase, shortSha, describeBuild } = require(path.join(cacheDir, 'apiBase.js'))
const { VEHICLE_SLIDER, vehiclesToSlider, sliderToVehicles } = require(path.join(cacheDir, 'simulationControls.js'))

test('checkApiBase accepts only same-origin values (F-01)', () => {
  for (const ok of [undefined, null, '', '   ', '/', '/backend']) assert.equal(checkApiBase(ok).ok, true, String(ok))
  for (const bad of ['https://predictive-logistics-sih-26251.onrender.com', 'http://localhost:8000', '//api.example.com', 'HTTPS://x.y', 'api.example.com']) {
    const v = checkApiBase(bad)
    assert.equal(v.ok, false, bad)
    assert.match(v.reason, /VITE_API_BASE/)
  }
  assert.match(checkApiBase('https://x.example').reason, /connect-src 'self'/)
})

test('shortSha shortens hex commit ids and rejects anything else', () => {
  assert.equal(shortSha('03d652a1b2c3d4e5f60718293a4b5c6d7e8f9012'), '03d652a')
  assert.equal(shortSha('03D652A'), '03d652a')
  for (const bad of [undefined, null, '', 'unknown', 'dev', '03d65', 'zzzzzzz']) assert.equal(shortSha(bad), null, String(bad))
})

test('vehicle slider moves in the same direction as its readout (F-15)', () => {
  assert.deepEqual(VEHICLE_SLIDER, { min: 50, max: 100 })
  assert.equal(vehiclesToSlider(1), 100)                       // baseline: full availability sits at the right-hand end
  assert.equal(vehiclesToSlider(0.5), 50)
  assert.equal(sliderToVehicles(80), 0.8)
  assert.ok(sliderToVehicles(90) > sliderToVehicles(60))      // moving right increases availability
  for (let n = VEHICLE_SLIDER.min; n <= VEHICLE_SLIDER.max; n++) assert.equal(vehiclesToSlider(sliderToVehicles(n)), n)
  assert.equal(sliderToVehicles(10), 0.5)                      // clamped to the API's accepted range [0.5, 1.0]
  assert.equal(sliderToVehicles(150), 1)
})

test('describeBuild flags version skew only when both commits are known (F-02/F-18)', () => {
  assert.deepEqual(describeBuild('03d652a1b2', '03d652a'), { web: '03d652a', api: '03d652a', skew: false })
  assert.deepEqual(describeBuild('03d652a', '7ae8532'), { web: '03d652a', api: '7ae8532', skew: true })
  assert.deepEqual(describeBuild('', 'unknown'), { web: null, api: null, skew: false })
  assert.deepEqual(describeBuild('03d652a', undefined), { web: '03d652a', api: null, skew: false })
})
