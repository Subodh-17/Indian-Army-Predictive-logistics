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
    view: 'gis',
    pathname: '/map',
    loc: 'Base_04',
    route: 'R03',
    scenario: undefined,
  })
  assert.deepEqual(parseRoute('/forecast', '?loc=Base_02&sup=Medical&h=30'), {
    view: 'fc',
    pathname: '/forecast',
    loc: 'Base_02',
    sup: 'Medical',
    h: 30,
    scenario: undefined,
  })
  assert.deepEqual(parseRoute('/inventory', '?loc=Base_01&status=CRITICAL'), {
    view: 'inv',
    pathname: '/inventory',
    loc: 'Base_01',
    sup: undefined,
    status: 'CRITICAL',
    scenario: undefined,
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

test('a simulation preview is carried as ?preview= and never as the applied ?scenario=', () => {
  const sc = { demand: 0.3, weather: 0, road: 0, vehicles: 1 }
  // Simulation run writes only the preview; the URL must not mean "applied".
  const url = buildPath({ view: 'sim', preview: sc })
  assert.equal(url, '/simulation?preview=d0.3-w0-r0-v1')
  const parsed = parseRoute('/simulation', '?preview=d0.3-w0-r0-v1')
  assert.equal(parsed.scenario, undefined, 'Back/reload of a preview URL must not apply the scenario')
  assert.deepEqual(parsed.preview, sc)

  // With an applied scenario as well, both survive and stay distinct.
  const applied = { demand: 0.1, weather: 0.5, road: 0, vehicles: 1 }
  const both = parseRoute('/simulation', buildPath({ view: 'sim', preview: sc }, applied).split('?')[1])
  assert.deepEqual(both.preview, sc)
  assert.deepEqual(both.scenario, applied)

  // The preview belongs to the Simulation page only: other views neither read nor write it.
  assert.equal(parseRoute('/dashboard', '?preview=d0.3-w0-r0-v1').preview, undefined)
  assert.equal(buildPath({ view: 'dash', preview: sc }), '/dashboard')
  // A baseline preview adds nothing to the URL.
  assert.equal(buildPath({ view: 'sim', preview: { demand: 0, weather: 0, road: 0, vehicles: 1 } }), '/simulation')
})

test('dashboard selection round-trips through the URL', () => {
  const url = buildPath({ view: 'dash', loc: 'Base_03', route: 'R07' })
  assert.equal(url, '/dashboard?loc=Base_03&route=R07')
  const r = parseRoute('/dashboard', url.split('?')[1])
  assert.equal(r.view, 'dash')
  assert.equal(r.loc, 'Base_03')
  assert.equal(r.route, 'R07')
  assert.equal(buildPath({ view: 'dash' }), '/dashboard')
})

test('closed routes, depots out of use and a supply delay survive a shared link', () => {
  const { sameScenario } = require(path.join(cacheDir, 'router.js'))
  const sc = { demand: 0, weather: 0, road: 0, vehicles: 1, delay_days: 3, closed_routes: ['R03', 'R08'], closed_depots: ['Depot_A'] }
  const url = buildPath({ view: 'dash' }, sc)
  assert.deepEqual(parseRoute(...url.split('?')).scenario, sc)
  assert.equal(sameScenario(sc, { ...sc, closed_routes: ['R08', 'R03'] }), true)
  assert.equal(sameScenario(sc, { ...sc, closed_routes: ['R03'] }), false)
  assert.equal(encodeScenarioParam({ demand: 0, weather: 0, road: 0, vehicles: 1, closed_routes: [], delay_days: 0 }), undefined)
  assert.equal(decodeScenarioParam('d0-w0-r0-v1~x<script>'), undefined)
})

test('fractional, negative, extreme delay_days and duplicate route IDs round-trip cleanly', () => {
  const base = { demand: 0, weather: 0, road: 0, vehicles: 1 }
  const enc = encodeScenarioParam({ ...base, delay_days: 1.5, closed_routes: ['R03', 'R01', 'R03'] })
  assert.equal(enc, 'd0-w0-r0-v1~t1.5~xR01,R03')
  const dec = decodeScenarioParam(enc)
  assert.equal(dec?.delay_days, 1.5)
  assert.deepEqual(dec?.closed_routes, ['R01', 'R03'])
  assert.equal(encodeScenarioParam({ ...base, delay_days: -2 }), undefined)
  assert.equal(encodeScenarioParam({ ...base, delay_days: 99 }), 'd0-w0-r0-v1~t7')
  assert.equal(decodeScenarioParam('d0-w0-r0-v1~t7.99'), undefined)
  assert.deepEqual(decodeScenarioParam('d0-w0-r0-v1~xR03,R03,R01')?.closed_routes, ['R03', 'R01'])
})
