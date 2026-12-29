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
const { POLL, nextDelay, createPoller, healthSignature } = require(path.join(cacheDir, 'polling.js'))

const flush = () => new Promise(r => setImmediate(r))

/** Fake clock + page visibility. `results` supplies successive poll signatures (the last one repeats). */
function harness(results = ['a']) {
  let now = 0, seq = 0, hidden = false
  const timers = new Map()
  const calls = []
  const deps = {
    isHidden: () => hidden,
    setTimer: (fn, ms) => { const id = ++seq; timers.set(id, { fn, at: now + ms }); return id },
    clearTimer: id => { timers.delete(id) },
  }
  const run = async () => { calls.push(now); return results[Math.min(calls.length - 1, results.length - 1)] }
  const poller = createPoller(run, deps)
  async function advance(ms) {
    const end = now + ms
    for (;;) {
      const due = [...timers.entries()].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at)[0]
      if (!due) break
      timers.delete(due[0]); now = due[1].at; due[1].fn(); await flush()
    }
    now = end
  }
  return { poller, calls, advance, setHidden: h => { hidden = h }, pending: () => timers.size, now: () => now }
}

test('nextDelay slows down only after repeated identical results', () => {
  assert.equal(nextDelay(0), POLL.baseMs)
  assert.equal(nextDelay(POLL.stableAfter - 1), POLL.baseMs)
  assert.equal(nextDelay(POLL.stableAfter), POLL.slowMs)
})

test('polls at the base interval, then backs off to 60 s while the result is unchanged', async () => {
  const h = harness(['same'])
  h.poller.start(); await flush()
  assert.deepEqual(h.calls, [0])
  await h.advance(10_000 * 3)                       // results 2..4: unchanged count reaches 3 after the 4th poll
  assert.deepEqual(h.calls, [0, 10_000, 20_000, 30_000])
  await h.advance(59_999)
  assert.equal(h.calls.length, 4)                    // slowed down: nothing before 60 s
  await h.advance(1)
  assert.equal(h.calls.length, 5)
})

test('a change in the result returns to the base interval', async () => {
  const h = harness(['a', 'a', 'a', 'a', 'b'])
  h.poller.start(); await flush()
  await h.advance(30_000)                            // 4 identical polls -> slow
  await h.advance(60_000)                            // 5th poll returns 'b' (changed)
  const t = h.now()
  await h.advance(10_000)
  assert.equal(h.calls.at(-1), t + 10_000)
})

test('no requests while hidden; an immediate poll when the tab becomes visible again (AC-9)', async () => {
  const h = harness(['x'])
  h.poller.start(); await flush()
  h.setHidden(true); h.poller.visibilityChanged()
  assert.equal(h.pending(), 0)
  const before = h.calls.length
  await h.advance(120_000)
  assert.equal(h.calls.length, before)               // hidden for 2 minutes: zero requests
  h.setHidden(false); h.poller.visibilityChanged(); await flush()
  assert.equal(h.calls.length, before + 1)           // immediately on return (well within 1 s)
  assert.equal(h.calls.at(-1), h.now())
})

test('a timer that fires while hidden does not poll', async () => {
  const h = harness(['x'])
  h.poller.start(); await flush()
  h.setHidden(true)                                  // hidden without a visibilitychange event having been delivered yet
  await h.advance(10_000)
  assert.equal(h.calls.length, 1)
})

test('stop cancels everything', async () => {
  const h = harness(['x'])
  h.poller.start(); await flush()
  h.poller.stop()
  await h.advance(300_000)
  assert.equal(h.calls.length, 1)
  assert.equal(h.pending(), 0)
})

test('healthSignature ignores component order and reflects status changes', () => {
  const a = healthSignature({ status: 'ok', database: { connected: true }, components: { api: { status: 'up' }, db: { status: 'up' } } })
  const b = healthSignature({ status: 'ok', database: { connected: true }, components: { db: { status: 'up' }, api: { status: 'up' } } })
  assert.equal(a, b)
  assert.notEqual(a, healthSignature({ status: 'degraded', database: { connected: false }, components: { api: { status: 'up' }, db: { status: 'down' } } }))
  assert.equal(healthSignature(null), null)
})

test('a sleeping service is asked every 20 s, and at the base rate again once it answers', async () => {
  const h = harness([null, null, null, null, null, 'ok', 'ok'])
  h.poller.start(); await flush()
  await h.advance(10_000 + 4 * 20_000)
  assert.deepEqual(h.calls, [0, 10_000, 30_000, 50_000, 70_000, 90_000])
  await h.advance(10_000)
  assert.equal(h.calls.at(-1), 100_000)
})

test('a service that stays down is polled once a minute after about four minutes', () => {
  assert.equal(nextDelay(0, POLL.wakeTries), POLL.wakeMs)
  assert.equal(nextDelay(0, POLL.wakeTries + 1), POLL.slowMs)
})
