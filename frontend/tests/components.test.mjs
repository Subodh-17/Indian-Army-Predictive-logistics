// Real components and hooks, loaded through Vite so that JSX and import.meta.env work without a browser.
import assert from 'node:assert/strict'
import path from 'node:path'
import test, { after, before } from 'node:test'
import { fileURLToPath } from 'node:url'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

let vite
before(async () => {
  vite = await createServer({ root: path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'), configFile: false, appType: 'custom', logLevel: 'error', server: { middlewareMode: true, hmr: false, ws: false, watch: null }, optimizeDeps: { noDiscovery: true } })
})
after(() => vite.close())

const text = html => html.replace(/<[^>]+>/g, '').replace(/&#x27;/g, "'").replace(/\s+/g, ' ')
const decision = {
  rank: 1, location: 'Base_04', supply: 'Water', status: 'CRITICAL', score: 76, days_cover: 1.7, stockout_date: '2026-06-20', need: 13850, allocated: 13850, unmet: 0, unmet_reason: '',
  minimum_need: 4200, minimum_unmet: 0, depot: 'Depot_A', route_id: 'R03', eta_h: 5.3, route_risk: 0.4, route_risk_level: 'MODERATE', headline: '', reason: '', components: {},
  legs: [{ vehicle: 'V002', route: 'R03', depot: 'Depot_A', quantity: 6700 }, { vehicle: 'V004', route: 'R08', depot: 'Depot_B', quantity: 7150 }],
}
const card = async item => {
  const { DecisionCard } = await vite.ssrLoadModule('/src/components/DecisionCard.tsx')
  return text(renderToStaticMarkup(createElement(DecisionCard, { item, onOpenMap() {}, onOpenForecast() {} })))
}

test('a dispatch from two depots names both depots with their quantities', async () => {
  const t = await card(decision)
  assert.match(t, /Send 13,850 of 13,850 units: Depot_A via R03 \(V002: 6,700 units\) and Depot_B via R08 \(V004: 7,150 units\)\./)
  assert.doesNotMatch(t, /minimum/)
})

test('a critical item below its minimum says how much is missing and why', async () => {
  const t = await card({ ...decision, allocated: 3000, unmet: 10850, minimum_unmet: 1200, unmet_reason: 'VEHICLE CAPACITY', legs: [{ ...decision.legs[0], quantity: 3000 }] })
  assert.match(t, /Below the minimum of 4,200 units: 1,200 missing, because every vehicle that can reach it is full or already on another route\./)
  const older = { ...decision }; delete older.minimum_need; delete older.minimum_unmet      // an API release without the new fields
  assert.doesNotMatch(await card(older), /minimum|undefined|NaN/)
})
