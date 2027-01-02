import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import path from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { entryProblem, newEntryId, stockAfter, submitDisabled } = require(path.join(
  path.dirname(fileURLToPath(import.meta.url)),
  '..',
  'node_modules',
  '.cache',
  'unit-tests',
  'stockEntry.js'
))

test('the preview shows the stock each kind of entry leaves', () => {
  assert.equal(stockAfter('COUNT', 1200, '500'), 500)
  assert.equal(stockAfter('RECEIVE', 1200, '500'), 1700)
  assert.equal(stockAfter('ISSUE', 1200, '1200'), 0)
  assert.equal(stockAfter('COUNT', 1200, ''), null)
})

test('an entry that the server would refuse is explained before it is sent', () => {
  assert.match(entryProblem('ISSUE', 1200, '1201'), /Only 1,200 scenario units are held here/)
  for (const bad of ['', '-5', '1e3', '12,000', 'abc', '1.25']) assert.ok(entryProblem('COUNT', 10, bad), bad)
  assert.ok(entryProblem('RECEIVE', 10, '0'))
  assert.ok(entryProblem('COUNT', 10, '1000001'))
  for (const ok of ['0', '12.5', ' 7 ']) assert.equal(entryProblem('COUNT', 10, ok), null)
})

test('entry numbers are accepted by the server pattern and never repeat', () => {
  const ids = Array.from({ length: 200 }, newEntryId)
  assert.ok(ids.every((i) => /^[A-Za-z0-9][A-Za-z0-9._:-]{7,63}$/.test(i)))
  assert.equal(new Set(ids).size, 200)
})

test('save again stays enabled after a lost reply even when reloaded stock fell below the issue (LOG-02)', () => {
  // Normal invalid ISSUE (e.g. held stock dropped from 100 to 20, trying to issue 80) stays disabled.
  assert.ok(entryProblem('ISSUE', 20, '80'))
  assert.equal(submitDisabled(false, null, false, false, false), true)
  // Retrying an unresolved entry id after status 0 / >=500 keeps "Save again" enabled.
  assert.equal(submitDisabled(false, null, false, false, true), false)
  // Still disabled while the retry request itself is in flight.
  assert.equal(submitDisabled(true, null, false, false, true), true)
  // Normal emptying rule is unchanged when not retrying.
  assert.equal(submitDisabled(false, 0, true, false, false), true)
  assert.equal(submitDisabled(false, 0, true, true, false), false)
})
