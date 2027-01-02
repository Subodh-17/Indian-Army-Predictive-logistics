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
  cutOffText,
  stockoutRows,
  statusReason,
  soonestStockouts,
  situationText,
  supplyPlan,
  planCounts,
  sortInventory,
  countByStatus,
  barPct,
} = require(path.join(cacheDir, 'insights.js'))

const row = (location, supply, days_left, status = 'CRITICAL', stock = 100) => ({ location, supply, days_left, status, stock })
const items = [row('Base_04', 'Water', 1.67), row('Base_03', 'Engineering', 1.5, 'CRITICAL', 900), row('Base_01', 'Food', 20, 'NORMAL', 50)]
const locations = [
  { id: 'Depot_A', kind: 'DEPOT', status: null },
  { id: 'Base_03', kind: 'FORWARD', status: 'CRITICAL' },
  { id: 'Base_04', kind: 'FORWARD', status: 'CRITICAL' },
  { id: 'Base_01', kind: 'FORWARD', status: 'NORMAL' },
]
const transport = {}
const need = (supply, n, allocated) => ({ supply, need: n, allocated, unmet: n - allocated })
const decisions = [need('Water', 13850, 13850), need('Food', 5850, 4700), need('Food', 900, 0)]

test('the soonest stockout is the lowest cover, not the first or highest-priority row', () => {
  assert.deepEqual(
    soonestStockouts(items).map((i) => i.supply),
    ['Engineering']
  )
  assert.deepEqual(soonestStockouts([]), [])
  const tied = [...items, row('Base_04', 'Food', 1.52), row('Base_03', 'Comms', 1.49)]
  assert.match(
    situationText({ locations, inventory_matrix: tied, transport, decisions })[1],
    /^3 supplies at Base_03 and Base_04 run out first, in 1\.5 days\.$/
  )
})

test('the situation text states only what the figures say', () => {
  assert.deepEqual(situationText({ locations, inventory_matrix: items, transport, decisions }), [
    '2 of 3 forward bases are critical: Base_03 and Base_04.',
    'Engineering at Base_03 runs out first, in 1.5 days.',
    'The plan covers 1 of 3 supply needs in full and 1 in part; 1 gets no dispatch.',
  ])
  const calm = situationText({ locations: locations.slice(3), inventory_matrix: items.slice(2), transport, decisions: [] })
  assert.deepEqual(calm, ['None of the 1 forward bases is critical.'])
  assert.match(
    situationText({ locations, inventory_matrix: items, transport, decisions: decisions.slice(0, 1) })[2],
    /covers every supply need in full \(1\)/
  )
})

test('a base that no open route reaches is named with the state of its routes', () => {
  const rt = (id, destination, blocked_reason = '') => ({ id, destination, feasible: !blocked_reason, blocked_reason })
  assert.equal(
    cutOffText({
      locations,
      routes: [rt('R01', 'Base_01'), rt('R02', 'Base_03'), rt('R03', 'Base_04', 'ROUTE CLOSED'), rt('R08', 'Base_04')],
    }),
    null
  )
  assert.equal(
    cutOffText({
      locations,
      routes: [rt('R01', 'Base_01'), rt('R02', 'Base_03'), rt('R03', 'Base_04', 'ROUTE CLOSED'), rt('R08', 'Base_04', 'DEPOT OUT OF USE')],
    }),
    'Base_04 (R03 closed, R08 depot out of use) is cut off: no usable route, so nothing can be delivered there.'
  )
  assert.match(
    cutOffText({ locations, routes: [rt('R01', 'Base_01', 'NO AVAILABLE VEHICLE'), rt('R03', 'Base_04')] }),
    /^Base_03 \(no route\) and Base_01 \(R01 no vehicle\) are cut off/
  )
})

test('quantities are kept per supply and never added across supplies', () => {
  const plan = supplyPlan({ transport, decisions })
  assert.deepEqual(
    plan.map((s) => [s.supply, s.need, s.allocated, s.unmet]),
    [
      ['Food', 6750, 4700, 2050],
      ['Water', 13850, 13850, 0],
    ]
  )
  assert.deepEqual(planCounts(plan), { needs: 3, full: 1, partial: 1, none: 1 })
  assert.equal(supplyPlan({ transport, decisions: Array(20).fill(decisions[0]) }), null) // the list may be cut off: no figure rather than a wrong one
  assert.equal(supplyPlan({ transport: { by_supply: plan }, decisions: [] }), plan)
})

test('critical items below their minimum are counted, and an older API without the field adds nothing', () => {
  const low = (n) =>
    situationText({ locations, inventory_matrix: items, decisions, transport: { critical_below_minimum: Array(n).fill({}) } })[3]
  assert.equal(low(1), '1 critical item gets less than the minimum; the transport plan says why.')
  assert.match(low(3), /^3 critical items get less than the minimum/)
  assert.equal(low(0), undefined)
})

test('zero-demand items (days_left: null) are skipped by soonestStockouts and sort last ascending', () => {
  const withIdle = [...items, row('Base_01', 'Comms', null, 'NORMAL', 500)]
  assert.deepEqual(
    soonestStockouts(withIdle).map((i) => i.supply),
    ['Engineering']
  )
  assert.deepEqual(soonestStockouts([row('Base_01', 'Comms', null, 'NORMAL', 500)]), [])
  assert.deepEqual(
    sortInventory(withIdle, 'days_left', false).map((i) => i.days_left),
    [1.5, 1.67, 20, null]
  )
  assert.deepEqual(
    sortInventory(withIdle, 'days_left', true).map((i) => i.days_left),
    [null, 20, 1.67, 1.5]
  )
})

test('inventory sorting: severity order for status, numeric for figures, input untouched', () => {
  assert.deepEqual(
    sortInventory(items, 'days_left', false).map((i) => i.days_left),
    [1.5, 1.67, 20]
  )
  assert.deepEqual(
    sortInventory(items, 'stock', true).map((i) => i.stock),
    [900, 100, 50]
  )
  assert.deepEqual(
    sortInventory(items, 'status', false).map((i) => i.supply),
    ['Engineering', 'Water', 'Food']
  )
  assert.equal(items[0].supply, 'Water')
  assert.deepEqual(countByStatus(items), { CRITICAL: 2, WARNING: 0, NORMAL: 1 })
})

test('bars never leave their track and never hide a non-zero value', () => {
  assert.equal(barPct(0, 100), 0)
  assert.equal(barPct(5, 0), 0)
  assert.equal(barPct(0.01, 100), 2)
  assert.equal(barPct(500, 100), 100)
  assert.equal(barPct(25, 100), 25)
})

const ranged = {
  ...row('Base_01', 'Fuel', 4.2, 'WARNING'),
  stockout_date: '2026-06-23',
  lead_days: 4,
  route_feasible: true,
  days_earliest: 3.6,
  stockout_earliest: '2026-06-22',
  days_latest: 5.1,
  stockout_latest: '2026-06-24',
  status_basis: 'expected_date',
}

test('the stock-out is shown as earliest, expected and latest', () => {
  assert.deepEqual(stockoutRows(ranged), [
    ['Earliest stock-out', '22 Jun 2026 (3.6 days)'],
    ['Expected stock-out', '23 Jun 2026 (4.2 days)'],
    ['Latest stock-out', '24 Jun 2026 (5.1 days)'],
  ])
  const none = {
    ...ranged,
    days_left: null,
    stockout_date: null,
    days_earliest: null,
    stockout_earliest: null,
    days_latest: null,
    stockout_latest: null,
  }
  assert.deepEqual(
    stockoutRows(none).map((r) => r[1]),
    ['Beyond the 30-day forecast', 'No stock-out within 365 days', 'Beyond the 30-day forecast']
  )
})

test('the text names what raised the status and warns when only the earliest date is too soon', () => {
  assert.equal(
    statusReason(ranged),
    'Warning because of the expected date, not the earliest. If use stays at the top of its range, stock runs out before resupply arrives.'
  )
  assert.equal(statusReason({ ...ranged, status: 'CRITICAL', days_left: 3.8 }), 'Critical because of the expected date, not the earliest.')
  assert.match(
    statusReason({ ...ranged, status_basis: 'safety_stock', lead_days: 1 }),
    /^Warning because stock is below the safety level, not because of a stock-out date\.$/
  )
  assert.match(
    statusReason({ ...ranged, status: 'NORMAL', status_basis: null, lead_days: 1 }),
    /^Normal is judged on the expected date, not the earliest\.$/
  )
  assert.doesNotMatch(statusReason({ ...ranged, route_feasible: false, lead_days: null }), /resupply/)
})

test('an API release without the range shows no range', () => {
  const old = row('Base_01', 'Fuel', 4.2)
  assert.deepEqual(stockoutRows(old), [])
  assert.equal(statusReason(old), null)
})
