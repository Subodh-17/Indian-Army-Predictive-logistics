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
const { SessionResponseCache } = require(path.join(cacheDir, 'apiCache.js'))

test('resetSession clears entries and rejects in-flight writes from prior auth generation', () => {
  const cache = new SessionResponseCache(4)
  const genBefore = cache.currentGeneration()
  assert.equal(cache.set('/api/users', [{ id: 1 }], 100, genBefore), true)
  assert.equal(cache.size, 1)

  cache.resetSession()
  assert.equal(cache.size, 0)
  assert.equal(cache.get('/api/users'), undefined)
  assert.ok(cache.currentGeneration() > genBefore)

  // In-flight GET started before logout / 401 expiry must not repopulate the cache
  assert.equal(cache.set('/api/users', [{ id: 1, secret: true }], 200, genBefore), false)
  assert.equal(cache.size, 0)

  // Requests started in the new auth generation cache normally
  const genAfter = cache.currentGeneration()
  assert.equal(cache.set('/api/locations', [], 300, genAfter), true)
  assert.equal(cache.size, 1)
})

test('cache stays bounded with LRU eviction and invalidate rejects in-flight writes from prior generation', () => {
  const cache = new SessionResponseCache(2)
  const gen = cache.currentGeneration()
  cache.set('/a', 1, 1, gen)
  cache.set('/b', 2, 2, gen)
  // Refreshing /a keeps it ahead of /b in insertion order
  assert.equal(cache.set('/a', 10, 2, gen), true)
  cache.set('/c', 3, 3, gen)
  assert.equal(cache.size, 2)
  assert.equal(cache.get('/b'), undefined)
  assert.equal(cache.get('/a').data, 10)
  assert.equal(cache.get('/c').data, 3)

  cache.invalidate()
  assert.equal(cache.size, 0)
  assert.ok(cache.currentGeneration() > gen)
  // In-flight GET started before invalidation must not repopulate the cache
  assert.equal(cache.set('/d', 4, 4, gen), false)
  assert.equal(cache.size, 0)

  const genAfter = cache.currentGeneration()
  assert.equal(cache.set('/d', 4, 4, genAfter), true)
  assert.equal(cache.size, 1)
  assert.equal(cache.get('/d').data, 4)
})

test('concurrent generations and repeated invalidations only accept writes from the latest generation', () => {
  const cache = new SessionResponseCache(4)
  const g0 = cache.currentGeneration()
  cache.invalidate()
  const g1 = cache.currentGeneration()
  cache.resetSession()
  const g2 = cache.currentGeneration()

  assert.ok(g0 < g1 && g1 < g2)
  assert.equal(cache.set('/items', ['g0'], 10, g0), false)
  assert.equal(cache.set('/items', ['g1'], 20, g1), false)
  assert.equal(cache.size, 0)
  assert.equal(cache.set('/items', ['g2'], 30, g2), true)
  assert.equal(cache.get('/items').data[0], 'g2')
})

test('auth.tsx resets session cache in adopt() and both before and after logout request', () => {
  const src = fs.readFileSync(path.resolve(__dirname, '../src/auth.tsx'), 'utf8')
  const adoptBlock = src.slice(src.indexOf('const adopt ='), src.indexOf('const recheck ='))
  assert.ok(adoptBlock.includes('resetApiSessionCache()'), 'adopt() must reset session cache')
  const logoutBlock = src.slice(src.indexOf('const logout ='), src.indexOf('const can ='))
  const preIdx = logoutBlock.indexOf('resetApiSessionCache()')
  const postIdx = logoutBlock.indexOf("post('/api/auth/logout')")
  const finallyIdx = logoutBlock.search(/finally \{\s*resetApiSessionCache\(\)\s*\}/)
  assert.ok(preIdx !== -1 && postIdx !== -1 && preIdx < postIdx, 'logout() must reset session cache before logout POST')
  assert.ok(finallyIdx > postIdx, 'logout() must keep resetApiSessionCache() in finally')
})
