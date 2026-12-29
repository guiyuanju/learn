import { gunzipSync } from 'fflate'

// 进度的存取和合并。进度先写本地，解锁后和 private 仓库里的 progress.json 双向合并。
const enc = new TextEncoder(), dec = new TextDecoder()
export const b64 = u => btoa(Array.from(new Uint8Array(u), c => String.fromCharCode(c)).join(''))
export const unb64 = s => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0))
const b64url = u => b64(u).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')

// { items: { 章节 id: { r: 0|1, t: 毫秒 } }, last: { 书 id: { id: 章节 id, t } } }，每个键取较新的一条。
// 远端内容不可信：只接受已知形状，不留其他字段。
export function merge(a, b) {
  const pick = (x, y, ok) => {
    const out = {}
    for (const src of [x, y]) for (const [k, v] of Object.entries(src ?? {}))
      if (v && Number.isFinite(v.t) && ok(v) && !(out[k]?.t >= v.t)) out[k] = v
    return out
  }
  return {
    items: Object.fromEntries(Object.entries(pick(a?.items, b?.items, v => v.r === 0 || v.r === 1)).map(([k, v]) => [k, { r: v.r, t: v.t }])),
    last: Object.fromEntries(Object.entries(pick(a?.last, b?.last, v => typeof v.id === 'string')).map(([k, v]) => [k, { id: v.id, t: v.t }])),
  }
}
const canon = o => JSON.stringify(o, (k, v) => v && typeof v === 'object' ? Object.fromEntries(Object.entries(v).sort(([x], [y]) => x < y ? -1 : 1)) : v)
export const same = (a, b) => canon(merge(a, {})) === canon(merge(b, {}))

export async function deriveKey(vault, pass) {
  const base = await crypto.subtle.importKey('raw', enc.encode(pass.trim()), 'PBKDF2', false, ['deriveBits'])
  return new Uint8Array(await crypto.subtle.deriveBits({ name: 'PBKDF2', hash: 'SHA-256', salt: unb64(vault.salt), iterations: vault.iter }, base, 256))
}
export const importKey = raw => crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['decrypt'])
export const keyToHash = b64url
export async function openVault(vault, key) {
  const plain = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: unb64(vault.iv) }, key, unb64(vault.data))
  return JSON.parse(dec.decode(plain))
}

// 正文：12 字节 iv + AES-GCM(gzip(html))。
export const openSealed = async (buf, cek) => (await openBytes(buf, cek)).text()
// 原书的页面图用同样的格式，取出来是 WebP。
export async function openBytes(buf, cek) {
  const key = await importKey(unb64(cek))
  const zip = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: buf.slice(0, 12) }, key, buf.slice(12))
  if (typeof DecompressionStream === 'undefined') return new Response(gunzipSync(new Uint8Array(zip)))
  return new Response(new Blob([zip]).stream().pipeThrough(new DecompressionStream('gzip')))
}

export class Remote {
  constructor({ repo, token }, fetcher = (...a) => fetch(...a)) {
    this.url = `https://api.github.com/repos/${repo}/contents/progress.json`
    this.headers = { authorization: `Bearer ${token}`, accept: 'application/vnd.github+json' }
    this.fetch = fetcher
  }
  async pull() {
    const r = await this.fetch(this.url, { headers: this.headers, cache: 'no-store' })
    if (r.status === 404) return { data: {}, sha: undefined }
    if (!r.ok) throw new Error(`GitHub ${r.status}`)
    const j = await r.json()
    return { data: JSON.parse(dec.decode(unb64(j.content.replace(/\s/g, '')))), sha: j.sha }
  }
  // 返回合并后的进度。别的设备抢先写入时 GitHub 回 409/422，重新拉取再合并。
  async sync(local, withLast = true) {
    for (let i = 0; i < 4; i++) {
      const { data, sha } = await this.pull()
      const merged = merge(data, local)
      if (same(merged, withLast ? data : { items: data.items, last: merged.last })) return merged
      const r = await this.fetch(this.url, {
        method: 'PUT', headers: this.headers,
        body: JSON.stringify({ message: 'Update progress', content: b64(enc.encode(JSON.stringify(merged, null, 1))), sha }),
      })
      if (r.ok) return merged
      if (r.status !== 409 && r.status !== 422) throw new Error(`GitHub ${r.status}`)
    }
    throw new Error('同步冲突，请稍后重试')
  }
}
