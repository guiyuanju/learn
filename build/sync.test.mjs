import test from 'node:test'
import assert from 'node:assert/strict'
import { randomBytes } from 'node:crypto'
import { gzipSync } from 'node:zlib'
import { b64, deriveKey, importKey, merge, openSealed, openVault, Remote } from '../assets/sync.js'
import { encrypt, makePassword, makeVault } from './crypt.mjs'

test('merge keeps the newer record per key and drops malformed data', () => {
  const a = { items: { x: { r: 1, t: 1 }, y: { r: 1, t: 5 } }, last: { b: { id: 'x', t: 1 } } }
  const b = { items: { x: { r: 0, t: 2 }, y: { r: 0, t: 4 }, z: { r: '<img>', t: 9 }, w: null }, last: { b: { id: 'y', t: 2, evil: 1 } } }
  const want = { items: { x: { r: 0, t: 2 }, y: { r: 1, t: 5 } }, last: { b: { id: 'y', t: 2 } } }
  assert.deepEqual(merge(a, b), want)
  assert.deepEqual(merge(b, a), want)
  assert.deepEqual(merge(null, {}), { items: {}, last: {} })
})

test('vault opens with its password only', async () => {
  const pass = makePassword(), v = await makeVault(pass, { token: 't' }, 1000)
  assert.deepEqual(await openVault(v, await importKey(await deriveKey(v, ` ${pass} `))), { token: 't' })
  await assert.rejects(deriveKey(v, 'wrong').then(importKey).then(k => openVault(v, k)))
})

function github(data) {
  const s = { data, sha: 1, puts: 0, race: null }
  s.fetch = async (url, o = {}) => {
    if (o.method !== 'PUT') return s.data ? Response.json({ sha: String(s.sha), content: b64(new TextEncoder().encode(JSON.stringify(s.data))) }) : new Response('', { status: 404 })
    if (s.race) { s.data = s.race; s.race = null; s.sha++ }
    const b = JSON.parse(o.body)
    if (s.data && b.sha !== String(s.sha)) return new Response('', { status: 409 })
    s.puts++; s.sha++; s.data = JSON.parse(Buffer.from(b.content, 'base64').toString())
    return Response.json({})
  }
  return s
}
const item = (k, t) => ({ items: { [k]: { r: 1, t } }, last: {} })

test('sync creates the file, then skips writes when nothing changed', async () => {
  const g = github(null), r = new Remote({ repo: 'a/b', token: 't' }, g.fetch)
  await r.sync(item('x', 1)); await r.sync(item('x', 1))
  assert.equal(g.puts, 1)
})

test('sync keeps both changes when another device writes first', async () => {
  const g = github(item('x', 1)); g.race = merge(item('x', 1), item('phone', 2))
  const out = await new Remote({ repo: 'a/b', token: 't' }, g.fetch).sync(item('kindle', 3))
  assert.deepEqual(Object.keys(out.items).sort(), ['kindle', 'phone', 'x'])
  assert.deepEqual(g.data, out)
})

test('sync without withLast does not write for a changed last-read position alone', async () => {
  const g = github(item('x', 1)), r = new Remote({ repo: 'a/b', token: 't' }, g.fetch)
  const local = { ...item('x', 1), last: { b: { id: 'x', t: 9 } } }
  await r.sync(local, false); assert.equal(g.puts, 0)
  await r.sync(local, true); assert.equal(g.puts, 1)
})

test('a sealed chapter opens with the content key and nothing else', async () => {
  const cek = randomBytes(32), html = '<p>Γ ⊢ t : T</p>'.repeat(50)
  const { iv, data } = await encrypt(cek, gzipSync(html))
  const file = new Uint8Array(Buffer.concat([iv, data])).buffer
  assert.equal(await openSealed(file, b64(cek)), html)
  await assert.rejects(openSealed(file, b64(randomBytes(32))))
})
