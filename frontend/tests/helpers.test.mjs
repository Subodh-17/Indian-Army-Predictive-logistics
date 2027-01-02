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
const {
  fx,
  metricValue,
  dd,
  formatCover,
  describeFreshness,
  statusColor,
  riskColor,
  riskLevel,
  weatherLabel,
  roadLabel,
  plainFallback,
} = require(path.join(cacheDir, 'format.js'))
const { legsText, corridorText, mainRoute, buildActions, coverAdvice, tone, criticalityLabel } = require(path.join(
  cacheDir,
  'recommend.js'
))

test('advice names every cause of a short plan, and only those', () => {
  const s = { demand: 0, weather: 0, road: 0, vehicles: 1 }
  assert.equal(
    coverAdvice({ ...s, closed_routes: ['R03'] }, ['VEHICLE CAPACITY'], true),
    'Reopen R03; request surge transport; defer low-criticality supplies.'
  )
  assert.equal(
    coverAdvice({ ...s, closed_depots: ['Depot_A'] }, ['DEPOT STOCK'], true),
    'Reopen Depot_A; restock the depots that have run out; defer low-criticality supplies.'
  )
  assert.equal(
    coverAdvice({ ...s, closed_depots: ['Depot_A'], vehicles: 0.5 }, ['NO FEASIBLE ROUTE', 'VEHICLE CAPACITY'], true),
    'Reopen Depot_A; restore fleet availability toward 100% (scenario: 50%); arrange air supply for the bases that no route reaches; request surge transport; defer low-criticality supplies.'
  )
  assert.equal(
    coverAdvice({ ...s, vehicles: 0.8 }, ['DEPOT STOCK'], false),
    'Restock the depots that have run out; defer low-criticality supplies.'
  )
  assert.equal(
    coverAdvice({ ...s, weather: 1 }, ['NO FEASIBLE ROUTE'], true),
    'Reopen a route or arrange air supply for the bases that no route reaches; defer low-criticality supplies.'
  )
  assert.equal(
    coverAdvice({ ...s, closed_routes: ['R08'] }, ['VEHICLE CAPACITY'], false),
    'Request surge transport; defer low-criticality supplies.'
  )
})

test('two saved runs that differ by less than one do not look equal', () => {
  assert.deepEqual(
    ['mean_days_cover', 'weather_index', 'mean_eta_delay_h', 'critical_items'].map((m, i) => metricValue(m, [6.84, 0.432, 1.98, 7][i])),
    ['6.8', '0.43', '2.0', '7']
  )
  assert.notEqual(metricValue('mean_days_cover', 6.71), metricValue('mean_days_cover', 6.84))
  assert.equal(metricValue('mean_days_cover', null), '—')
})

test('format helpers format numbers, dates, and thresholds accurately', () => {
  assert.equal(fx(null), '—')
  assert.equal(fx(undefined), '—')
  assert.equal(fx(Number.NaN), '—')
  assert.equal(fx(1234.5, 1), '1,234.5')
  assert.equal(dd('2026-06-19'), '19 Jun')
  assert.equal(dd(null), '—')
  assert.equal(formatCover(null), '>365')
  assert.equal(formatCover(Number.POSITIVE_INFINITY), '>365')
  assert.equal(formatCover(1.54), '1.5')
  assert.equal(statusColor('CRITICAL'), 'rgb(var(--cr))')
  assert.equal(statusColor('WARNING'), 'rgb(var(--wr))')
  assert.equal(statusColor('NORMAL'), 'rgb(var(--ok))')
  assert.equal(riskLevel(0.1), 'LOW')
  assert.equal(riskLevel(0.35), 'MODERATE')
  assert.equal(riskLevel(0.75), 'HIGH')
  assert.equal(riskColor(0.2), 'rgb(var(--ok))')
  assert.equal(weatherLabel(0), 'Normal')
  assert.equal(weatherLabel(0.25), 'Elevated')
  assert.equal(weatherLabel(0.75), 'Heavy')
  assert.equal(weatherLabel(1), 'Severe')
  assert.equal(roadLabel(0), 'Good')
  assert.equal(roadLabel(0.4), 'Fair')
  assert.equal(roadLabel(0.8), 'Poor')
})

test('recommend helpers group multi-depot legs and build priority actions', () => {
  const legs = [
    { vehicle: 'V001', route: 'R03', depot: 'Depot_A', quantity: 4000 },
    { vehicle: 'V002', route: 'R03', depot: 'Depot_A', quantity: 5000 },
    { vehicle: 'V005', route: 'R08', depot: 'Depot_B', quantity: 4850 },
  ]
  assert.equal(legsText(legs), 'Depot_A via R03 (V001 + V002: 9,000) and Depot_B via R08 (V005: 4,850)')
  assert.equal(corridorText(legs, 'Base_04'), 'Depot_A → Base_04 via R03 and Depot_B → Base_04 via R08')
  assert.equal(mainRoute(legs), 'R03')

  const prio = [
    {
      rank: 1,
      location: 'Base_04',
      supply: 'Medical',
      status: 'CRITICAL',
      score: 92,
      components: {},
      days_cover: 1.5,
      stockout_date: '2026-06-21',
      replenish_qty: 13850,
      best_route: 'R03',
      route_feasible: true,
    },
    {
      rank: 2,
      location: 'Base_03',
      supply: 'Fuel',
      status: 'WARNING',
      score: 65,
      components: {},
      days_cover: 3.5,
      stockout_date: '2026-06-23',
      replenish_qty: 2000,
      best_route: null,
      route_feasible: false,
    },
  ]
  const alloc = {
    label: 'Test',
    total_need: 15850,
    fleet_capacity: 20000,
    allocated: 13850,
    unmet: 2000,
    capacity_left: 6150,
    unmet_by_reason: {},
    rows: [
      {
        rank: 1,
        location: 'Base_04',
        supply: 'Medical',
        score: 92,
        safety_deficit: 500,
        lead_days: 1.2,
        need: 13850,
        allocated: 13850,
        unmet: 0,
        status: 'FULL',
        unmet_reason: '',
        legs,
      },
      {
        rank: 2,
        location: 'Base_03',
        supply: 'Fuel',
        score: 65,
        safety_deficit: 200,
        lead_days: 1.8,
        need: 2000,
        allocated: 0,
        unmet: 2000,
        status: 'NOT SERVED',
        unmet_reason: 'NO FEASIBLE ROUTE',
        legs: [],
      },
    ],
    depot_stock_used: [],
    notes: [],
  }
  const routes = [
    {
      id: 'R03',
      depot: 'Depot_A',
      destination: 'Base_04',
      distance_km: 134,
      road_condition: 0.45,
      road_label: 'Fair',
      nominal_speed_kmh: 38,
      effective_speed_kmh: 25,
      eta_h: 5.3,
      delay_h: 1.8,
      weather_risk: 0.2,
      weather_level: 'LOW',
      risk: 0.4,
      risk_level: 'MODERATE',
      vehicle_capacity: 13500,
      feasible: true,
      blocked_reason: '',
      terrain: { type: 'Mountain pass', difficulty: 0.6, elevation_band: 2, elevation_label: 'High', risk: 0.62 },
      coordinates: [],
    },
  ]

  const actions = buildActions(prio, alloc, routes, 2)
  assert.equal(actions.length, 2)
  assert.equal(actions[0].route?.id, 'R03')
  assert.match(actions[0].headline, /^Dispatch 13,850 scenario units of Medical to Base_04:/)
  assert.match(actions[1].headline, /^No dispatch possible for Fuel at Base_03 \(no feasible route\)/)
  assert.equal(tone('CRITICAL'), 'cr')
  assert.equal(tone('WARNING'), 'wr')
  assert.equal(tone('NORMAL'), 'ok')
  assert.equal(criticalityLabel(0.95), 'Mission-critical')
  assert.equal(criticalityLabel(0.75), 'High')
  assert.equal(criticalityLabel(0.55), 'Medium')
  assert.equal(criticalityLabel(0.2), 'Lower')
})

test('forecast age is measured in real time, whatever the scenario date says', () => {
  const now = Date.parse('2026-12-23T00:00:00Z')
  const real = { historyThrough: '2026-06-18', forecastsGeneratedAt: '2026-10-24T00:00:00Z' }
  // a baseline, a moved and a missing scenario clock must not hide or invent staleness
  for (const scenarioNow of ['2026-06-19T06:00:00+00:00', '2027-01-01T00:00:00Z', null]) {
    const f = describeFreshness({ ...real, scenarioNow }, now)
    assert.equal(f.stale, true)
    assert.match(f.text, /forecasts computed 24 Oct 2026 \(60 d ago\)/)
    assert.equal(describeFreshness({ ...real, forecastsGeneratedAt: '2026-12-20T00:00:00Z', scenarioNow }, now).stale, false)
  }
  assert.match(describeFreshness({ ...real, scenarioNow: '2026-06-19T06:00:00+00:00' }, now).text, /^Scenario date 19 Jun 2026/)
  assert.equal(describeFreshness({}, now).stale, false)
})

test('the reason for not using the trained model reads as a sentence with the recorded numbers', () => {
  const recorded = JSON.parse(fs.readFileSync(path.resolve(__dirname, '../../ml/artifacts/forecast/v1/metadata.json'), 'utf8')).promotion
    .reason
  const text = plainFallback(`trained model not promoted: ${recorded}`)
  assert.match(text, /its error was 4\.34%, against 4\.00% for the statistical model/)
  assert.match(text, /held 99\.9% of the actual values, outside the accepted 70 to 90%/)
  assert.equal(plainFallback('model file missing'), 'model file missing')
})
