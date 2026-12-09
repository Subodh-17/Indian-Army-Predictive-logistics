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
const { parseRoute, buildPath, encodeScenarioParam, decodeScenarioParam } = require(path.join(cacheDir, 'router.js'))

test('parseRoute resolves all required canonical views and redirects root to /dashboard', () => {
  assert.equal(parseRoute('/').view, 'dash')
  assert.equal(parseRoute('/dashboard').view, 'dash')
  assert.deepEqual(parseRoute('/map', '?loc=Base_04&route=R03'), {
    view: 'gis', pathname: '/map', loc: 'Base_04', route: 'R03', scenario: undefined,
  })
  assert.deepEqual(parseRoute('/forecast', '?loc=Base_02&sup=Medical&h=30'), {
    view: 'fc', pathname: '/forecast', loc: 'Base_02', sup: 'Medical', h: 30, scenario: undefined,
  })
  assert.deepEqual(parseRoute('/inventory', '?loc=Base_01&status=CRITICAL'), {
    view: 'inv', pathname: '/inventory', loc: 'Base_01', sup: undefined, status: 'CRITICAL', scenario: undefined,
  })
  assert.equal(parseRoute('/simulation').view, 'sim')
  assert.equal(parseRoute('/models').view, 'mdl')
  assert.equal(parseRoute('/system').view, 'sys')
  assert.equal(parseRoute('/admin/users').view, 'usr')
})

test('parseRoute sanitises invalid query inputs and returns notfound for unknown paths', () => {
  const fcBad = parseRoute('/forecast', '?loc=<script>&sup=Fuel&h=999')
  assert.equal(fcBad.loc, undefined)
  assert.equal(fcBad.sup, 'Fuel')
  assert.equal(fcBad.h, 14)

  const invBad = parseRoute('/inventory', '?status=BOGUS')
  assert.equal(invBad.status, undefined)

  const nf = parseRoute('/unknown/subpath')
  assert.equal(nf.view, 'notfound')
  assert.equal(nf.pathname, '/unknown/subpath')
})

test('buildPath round-trips selections and non-baseline scenarios consistently', () => {
  const sc = { demand: 0.3, weather: 0.5, road: 0.2, vehicles: 0.8 }
  const encoded = encodeScenarioParam(sc)
  assert.equal(encoded, 'd0.3-w0.5-r0.2-v0.8')
  assert.deepEqual(decodeScenarioParam(encoded), sc)
  assert.equal(encodeScenarioParam({ demand: 0, weather: 0, road: 0, vehicles: 1 }), undefined)

  const url = buildPath({ view: 'fc', loc: 'Base_04', sup: 'Water', h: 7 }, sc)
  assert.equal(url, '/forecast?loc=Base_04&sup=Water&h=7&scenario=d0.3-w0.5-r0.2-v0.8')
  const round = parseRoute(url.split('?')[0], url.split('?')[1])
  assert.equal(round.view, 'fc')
  assert.equal(round.loc, 'Base_04')
  assert.equal(round.sup, 'Water')
  assert.equal(round.h, 7)
  assert.deepEqual(round.scenario, sc)
})
