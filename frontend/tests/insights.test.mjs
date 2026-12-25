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
const { soonestStockouts, situationText, sortInventory, countByStatus, barPct } = require(path.join(cacheDir, 'insights.js'))

const row = (location, supply, days_left, status = 'CRITICAL', stock = 100) => ({ location, supply, days_left, status, stock })
const items = [row('Base_04', 'Water', 1.67), row('Base_03', 'Engineering', 1.5, 'CRITICAL', 900), row('Base_01', 'Food', 20, 'NORMAL', 50)]
const locations = [{ id: 'Depot_A', kind: 'DEPOT', status: null }, { id: 'Base_03', kind: 'FORWARD', status: 'CRITICAL' }, { id: 'Base_04', kind: 'FORWARD', status: 'CRITICAL' }, { id: 'Base_01', kind: 'FORWARD', status: 'NORMAL' }]
const transport = { committed_units: 34000, total_need_units: 56750, unmet_units: 22750 }

test('the soonest stockout is the lowest cover, not the first or highest-priority row', () => {
  assert.deepEqual(soonestStockouts(items).map(i => i.supply), ['Engineering'])
  assert.deepEqual(soonestStockouts([]), [])
  const tied = [...items, row('Base_04', 'Food', 1.52), row('Base_03', 'Comms', 1.49)]
  assert.match(situationText({ locations, inventory_matrix: tied, transport })[1], /^3 supplies at Base_03 and Base_04 run out first, in 1\.5 days\.$/)
})

test('the situation text states only what the figures say', () => {
  assert.deepEqual(situationText({ locations, inventory_matrix: items, transport }), [
    '2 of 3 forward bases are critical: Base_03 and Base_04.',
    'Engineering at Base_03 runs out first, in 1.5 days.',
    'Planned dispatches cover 34,000 of 56,750 units needed and leave 22,750 unmet.'])
  const calm = situationText({ locations: locations.slice(3), inventory_matrix: items.slice(2), transport: { committed_units: 0, total_need_units: 0, unmet_units: 0 } })
  assert.deepEqual(calm, ['None of the 1 forward bases is critical.'])
  assert.match(situationText({ locations, inventory_matrix: items, transport: { committed_units: 500, total_need_units: 500, unmet_units: 0 } })[2], /cover all 500 units/)
})

test('critical items below their minimum are counted, and an older API without the field adds nothing', () => {
  const low = n => situationText({ locations, inventory_matrix: items, transport: { ...transport, critical_below_minimum: Array(n).fill({}) } })[3]
  assert.equal(low(1), '1 critical item gets less than the minimum; the transport plan says why.')
  assert.match(low(3), /^3 critical items get less than the minimum/)
  assert.equal(low(0), undefined)
})

test('zero-demand items (days_left: null) are skipped by soonestStockouts and sort last ascending', () => {
  const withIdle = [...items, row('Base_01', 'Comms', null, 'NORMAL', 500)]
  assert.deepEqual(soonestStockouts(withIdle).map(i => i.supply), ['Engineering'])
  assert.deepEqual(soonestStockouts([row('Base_01', 'Comms', null, 'NORMAL', 500)]), [])
  assert.deepEqual(sortInventory(withIdle, 'days_left', false).map(i => i.days_left), [1.5, 1.67, 20, null])
  assert.deepEqual(sortInventory(withIdle, 'days_left', true).map(i => i.days_left), [null, 20, 1.67, 1.5])
})

test('inventory sorting: severity order for status, numeric for figures, input untouched', () => {
  assert.deepEqual(sortInventory(items, 'days_left', false).map(i => i.days_left), [1.5, 1.67, 20])
  assert.deepEqual(sortInventory(items, 'stock', true).map(i => i.stock), [900, 100, 50])
  assert.deepEqual(sortInventory(items, 'status', false).map(i => i.supply), ['Engineering', 'Water', 'Food'])
  assert.equal(items[0].supply, 'Water')
  assert.deepEqual(countByStatus(items), { CRITICAL: 2, WARNING: 0, NORMAL: 1 })
})

test('bars never leave their track and never hide a non-zero value', () => {
  assert.equal(barPct(0, 100), 0); assert.equal(barPct(5, 0), 0); assert.equal(barPct(0.01, 100), 2); assert.equal(barPct(500, 100), 100); assert.equal(barPct(25, 100), 25)
})
