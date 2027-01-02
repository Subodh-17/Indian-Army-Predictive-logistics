// Real components and hooks, loaded through Vite so that JSX and import.meta.env work without a browser.
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import test, { after, before } from 'node:test'
import { fileURLToPath } from 'node:url'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

let vite
before(async () => {
  vite = await createServer({
    root: path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'),
    configFile: false,
    appType: 'custom',
    logLevel: 'error',
    server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  })
})
after(() => vite.close())

const text = (html) =>
  html
    .replace(/<[^>]+>/g, '')
    .replace(/&#x27;/g, "'")
    .replace(/\s+/g, ' ')
const decision = {
  rank: 1,
  location: 'Base_04',
  supply: 'Water',
  status: 'CRITICAL',
  score: 76,
  days_cover: 1.7,
  stockout_date: '2026-06-20',
  need: 13850,
  allocated: 13850,
  unmet: 0,
  unmet_reason: '',
  minimum_need: 4200,
  minimum_unmet: 0,
  depot: 'Depot_A',
  route_id: 'R03',
  eta_h: 5.3,
  route_risk: 0.4,
  route_risk_level: 'MODERATE',
  headline: '',
  reason: '',
  components: {},
  legs: [
    { vehicle: 'V002', route: 'R03', depot: 'Depot_A', quantity: 6700 },
    { vehicle: 'V004', route: 'R08', depot: 'Depot_B', quantity: 7150 },
  ],
}
const card = async (item) => {
  const { DecisionCard } = await vite.ssrLoadModule('/src/components/DecisionCard.tsx')
  return text(renderToStaticMarkup(createElement(DecisionCard, { item, onOpenMap() {}, onOpenForecast() {} })))
}

test('a dispatch from two depots names both depots with their quantities', async () => {
  const t = await card(decision)
  assert.match(t, /Send 13,850 of 13,850 scenario units: Depot_A via R03 \(V002: 6,700\) and Depot_B via R08 \(V004: 7,150\)\./)
  assert.doesNotMatch(t, /minimum/)
})

test('a critical item below its minimum says how much is missing and why', async () => {
  const t = await card({
    ...decision,
    allocated: 3000,
    unmet: 10850,
    minimum_unmet: 1200,
    unmet_reason: 'VEHICLE CAPACITY',
    legs: [{ ...decision.legs[0], quantity: 3000 }],
  })
  assert.match(
    t,
    /Below the minimum of 4,200 scenario units: 1,200 missing, because every vehicle that can reach it is full or already on another route\./
  )
  const older = { ...decision }
  delete older.minimum_need
  delete older.minimum_unmet // an API release without the new fields
  assert.doesNotMatch(await card(older), /minimum|undefined|NaN/)
})

test('the one-day error is never shown without the 14-day error and the weekly comparison', async () => {
  const { measuredError, MeasuredErrorKpis } = await vite.ssrLoadModule('/src/components/ModelRoles.tsx')
  const report = JSON.parse(fs.readFileSync(new URL('../../ml/reports/forecast_scenario_eval.json', import.meta.url), 'utf8'))
  const active = (family, adapter) => ({ active_forecast_model: { family, adapter } })
  const show = (err) => text(renderToStaticMarkup(createElement(MeasuredErrorKpis, { err, oneDay: 0.8, windowDays: 60, loading: false })))
  const t = show(measuredError(active('statistical', 'plain'), report))
  assert.match(t, /days 1 to 144\.0%Repeating last week gives 6\.6%\..*generated scenario data/)
  assert.match(t, /one day ahead0\.8%/)
  assert.equal(measuredError(active('machine_learning', 'weather'), report).model, report.by_horizon_bucket.h01_14.ml_weather_adapter.wape)
  assert.equal(measuredError(active('statistical', 'plain'), null), null)
  assert.doesNotMatch(show(null), /0\.8/)
})

test('the decision flow claims no approval step and adds no quantities across supplies', async () => {
  const { default: DecisionFlow } = await vite.ssrLoadModule('/src/components/DecisionFlow.tsx')
  const dash = {
    kpis: { supplies_at_risk_units: 54321, risk_index: 70, risk_band: 'HIGH' },
    data_coverage: { historical_records: 6000, forward_locations: 5, supply_types: 10 },
  }
  const alloc = { allocated: 33300, total_need: 41800, rows: [{ unmet: 0 }, { unmet: 5 }] }
  const t = text(renderToStaticMarkup(createElement(DecisionFlow, { dash, prio: [], alloc, actions: [] })))
  assert.match(t, /1 of 2 needs covered in full/)
  assert.doesNotMatch(t, /human approval|personnel|54,321|33,300|41,800/)
})

test('a sleeping server gets one health request; everything else waits until it answers', async () => {
  const saved = { window: globalThis.window, fetch: globalThis.fetch }
  const sent = [],
    replies = []
  const answer = (status, body) => replies.shift()({ ok: status === 200, status, headers: new Headers(), json: async () => body })
  Object.assign(globalThis, {
    window: globalThis,
    fetch: (url) => {
      sent.push(url)
      return new Promise((r) => replies.push(r))
    },
  })
  try {
    const { get } = await vite.ssrLoadModule('/src/api.ts?asleep')
    const page = [get('/api/locations'), get('/api/auth/session')].map((p) => p.catch((e) => e.code)),
      health = get('/api/health').catch((e) => e.code)
    await new Promise(setImmediate)
    assert.deepEqual(sent, ['/api/health'])
    answer(429, 'refused by the host')
    assert.deepEqual(await Promise.all([health, ...page]), ['SERVICE_ASLEEP', 'SERVICE_ASLEEP', 'SERVICE_ASLEEP'])
    assert.equal(await get('/api/locations').catch((e) => e.code), 'SERVICE_ASLEEP')
    assert.equal(sent.length, 1) // still nothing but the health request
    const again = get('/api/health')
    answer(200, { status: 'ok' })
    await again
    const data = get('/api/locations')
    await new Promise(setImmediate)
    answer(200, ['Base_01'])
    assert.deepEqual(await data, ['Base_01'])
  } finally {
    Object.assign(globalThis, saved)
  }
})

test('a slow reply never leaves the previous selection on screen, and a late reply for it is ignored', async () => {
  // The probe renders nothing, so React needs only these few DOM members.
  const doc = { nodeType: 9, addEventListener() {}, removeEventListener() {}, activeElement: null }
  const root = { nodeType: 1, nodeName: 'DIV', tagName: 'DIV', ownerDocument: doc, addEventListener() {}, removeEventListener() {} }
  const saved = { window: globalThis.window, document: globalThis.document, fetch: globalThis.fetch }
  Object.assign(globalThis, { window: globalThis, document: doc, HTMLIFrameElement: class {}, IS_REACT_ACT_ENVIRONMENT: true })
  const replies = {}
  globalThis.fetch = (url) =>
    new Promise((resolve) => {
      replies[url] = (body) => resolve({ ok: true, status: 200, json: async () => body })
    }) // deliberately ignores the abort signal
  try {
    const { act } = await import('react')
    const { createRoot } = await import('react-dom/client')
    const { get, useApi } = await vite.ssrLoadModule('/src/api.ts')
    const awake = get('/api/health')
    replies['/api/health']({})
    await awake // as on every page: the health check answers first
    const seen = []
    const Probe = ({ path }) => {
      const s = useApi(path)
      seen.push({ path, data: s.data, loading: s.loading })
      return null
    }
    const app = createRoot(root)
    const show = (path) =>
      act(async () => {
        app.render(createElement(Probe, { path }))
      })
    const reply = (url, body) =>
      act(async () => {
        replies[url](body)
      })
    const last = () => seen[seen.length - 1]

    await show('/water')
    await reply('/water', 'water')
    assert.deepEqual(last(), { path: '/water', data: 'water', loading: false })
    await show('/food')
    assert.deepEqual(last(), { path: '/food', data: null, loading: true })
    await show('/fuel')
    await reply('/fuel', 'fuel')
    await reply('/food', 'food')
    assert.deepEqual(last(), { path: '/fuel', data: 'fuel', loading: false })
    await show('/water')
    assert.deepEqual(last(), { path: '/water', data: 'water', loading: true }) // already fetched: shown at once while it refreshes
    for (const s of seen) assert.ok(s.data === null ? s.loading : s.path === '/' + s.data, JSON.stringify(s))
    await act(async () => {
      app.unmount()
    })
  } finally {
    Object.assign(globalThis, saved)
  }
})

test('a confirmation dialog that is working can be neither closed nor sent twice', async () => {
  const { ConfirmDialog } = await vite.ssrLoadModule('/src/components/ui.tsx')
  const html = (busy) =>
    renderToStaticMarkup(
      createElement(ConfirmDialog, {
        title: 'Reset?',
        consequence: '',
        phrase: 'RESET',
        confirmLabel: 'Reset',
        busy,
        onConfirm() {},
        onCancel() {},
      })
    )
  const cancel = (h) => h.match(/<button[^>]*confirm-cancel[^>]*>/)[0]
  assert.match(cancel(html(true)), / disabled=""/)
  assert.doesNotMatch(cancel(html(false)), / disabled=""/)
  assert.match(html(false), /for="([^"]+)-input"[\s\S]*id="\1-input"/)
})

test('a sleeping server offers a link that opens its own address, and no other failure does', async () => {
  const { ErrorBox } = await vite.ssrLoadModule('/src/components/ui.tsx')
  const { ApiError } = await vite.ssrLoadModule('/src/api.ts')
  const { WAKE_URL } = await vite.ssrLoadModule('/src/serviceStatus.ts')
  const box = (code) => renderToStaticMarkup(createElement(ErrorBox, { error: new ApiError(429, code, 'm'), onRetry() {} }))
  const asleep = box('SERVICE_ASLEEP')
  const link = asleep.match(/<a [^>]*>/)[0]
  assert.ok(link.includes(`href="${WAKE_URL}"`))
  assert.match(link, /target="_blank"/)
  assert.match(link, /rel="noopener noreferrer"/)
  assert.match(text(asleep), /Wake the server \(opens in a new tab\)/)
  assert.match(text(asleep), /Retry action/)
  for (const code of ['BACKEND_TIMEOUT', 'BACKEND_UNREACHABLE', 'RATE_LIMITED', 'DB_UNAVAILABLE', 'INTERNAL_ERROR'])
    assert.doesNotMatch(box(code), /<a /, code)
})

test('in-flight GET started before or during a mutation cannot repopulate the API cache with stale data', async () => {
  const doc = { nodeType: 9, addEventListener() {}, removeEventListener() {}, activeElement: null }
  const root = { nodeType: 1, nodeName: 'DIV', tagName: 'DIV', ownerDocument: doc, addEventListener() {}, removeEventListener() {} }
  const saved = { window: globalThis.window, document: globalThis.document, fetch: globalThis.fetch }
  Object.assign(globalThis, { window: globalThis, document: doc, HTMLIFrameElement: class {}, IS_REACT_ACT_ENVIRONMENT: true })
  const pending = []
  globalThis.fetch = (url, init) =>
    new Promise((resolve) => {
      pending.push({
        url,
        method: init?.method ?? 'GET',
        reply: (body, ok = true, status = 200) => resolve({ ok, status, headers: new Headers(), json: async () => body }),
      })
    })
  try {
    const { act, Fragment } = await import('react')
    const { createRoot } = await import('react-dom/client')
    const { get, invalidateApiCache, patch, post, resetApiSessionCache, useApi } = await vite.ssrLoadModule('/src/api.ts?cache-race')
    const health = get('/api/health')
    pending.shift().reply({})
    await health

    const states = {}
    const Probe = ({ path }) => {
      states[path] = useApi(path)
      return null
    }
    const DualProbe = ({ a, b }) =>
      createElement(
        Fragment,
        null,
        a ? createElement(Probe, { key: 'a', path: a }) : null,
        b ? createElement(Probe, { key: 'b', path: b }) : null
      )
    const app = createRoot(root)
    const mount = (a, b = null) =>
      act(async () => {
        app.render(createElement(DualProbe, { a, b }))
      })

    // 1. Concurrent GETs start before mutation and remain in flight
    await mount('/api/inventory', '/api/audit-log')
    const invGet1 = pending.shift()
    const auditGet1 = pending.shift()
    assert.equal(invGet1.url, '/api/inventory')
    assert.equal(auditGet1.url, '/api/audit-log')

    // 2. POST mutation starts (invalidating pre-mutation generation), while a new GET starts mid-flight
    let postDone = false
    const mut = post('/api/inventory/entries', { qty: 10 }).then((r) => {
      postDone = true
      return r
    })
    const postReq = pending.shift()
    assert.equal(postReq.method, 'POST')

    await mount('/api/inventory', '/api/locations')
    const locGetMid = pending.shift()
    assert.equal(locGetMid.url, '/api/locations')

    // 3. POST succeeds on server and settles (also invalidating mid-flight GETs)
    await act(async () => {
      postReq.reply({ ok: true })
      await mut
    })
    assert.equal(postDone, true)

    // 4. Both pre-mutation GET (/api/inventory) and mid-flight GET (/api/locations) resolve with stale data -> rejected & re-fetched
    await act(async () => {
      invGet1.reply(['stale-stock'])
      locGetMid.reply(['stale-loc'])
    })
    assert.equal(states['/api/inventory'].data, null)
    assert.equal(states['/api/locations'].data, null)
    const invGet2 = pending.shift()
    const locGet2 = pending.shift()
    assert.equal(invGet2.url, '/api/inventory')
    assert.equal(locGet2.url, '/api/locations')

    // 5. Even a failed PATCH (e.g. 500 after server-side change) invalidates in-flight GETs
    const patchPromise = patch('/api/users/1', { role: 'operator' }).catch((e) => e)
    const patchReq = pending.shift()
    assert.equal(patchReq.method, 'PATCH')
    await act(async () => {
      patchReq.reply({ detail: 'server error' }, false, 500)
      const err = await patchPromise
      assert.equal(err.status, 500)
    })
    await act(async () => {
      invGet2.reply(['stale-after-500'])
      locGet2.reply(['stale-loc-after-500'])
    })
    assert.equal(states['/api/inventory'].data, null)
    const invGet3 = pending.shift()
    const locGet3 = pending.shift()
    await act(async () => {
      invGet3.reply(['fresh-stock'])
      locGet3.reply(['fresh-loc'])
    })
    assert.deepEqual(states['/api/inventory'].data, ['fresh-stock'])
    assert.deepEqual(states['/api/locations'].data, ['fresh-loc'])

    // 6. Fresh mount of /api/inventory serves cached fresh data (never stale)
    await mount(null, null)
    await mount('/api/inventory', null)
    assert.deepEqual(states['/api/inventory'].data, ['fresh-stock'])

    // Explicit invalidateApiCache while GET is in flight prevents stale repopulation
    const invRefresh = pending.shift()
    invalidateApiCache()
    await act(async () => {
      invRefresh.reply(['stale-before-invalidate'])
    })
    const invGet4 = pending.shift()
    assert.equal(invGet4.url, '/api/inventory')
    await act(async () => {
      invGet4.reply(['fresh-stock-2'])
    })
    assert.deepEqual(states['/api/inventory'].data, ['fresh-stock-2'])

    // 7. resetApiSessionCache clears cached entries so a fresh mount starts from null
    resetApiSessionCache()
    await mount(null, null)
    await mount('/api/inventory', null)
    assert.equal(states['/api/inventory'].data, null)
    const invGet5 = pending.shift()
    await act(async () => {
      invGet5.reply(['fresh-stock-3'])
    })
    assert.deepEqual(states['/api/inventory'].data, ['fresh-stock-3'])

    await act(async () => {
      app.unmount()
    })
  } finally {
    Object.assign(globalThis, saved)
  }
})
