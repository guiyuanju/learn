// npm run seal -- <书 id> <明文目录>：把仓库外的 chNN.html、appX.html 压缩、加密成 content/<书 id>/ 下的 .bin。
// 目录里的 <页码>.webp（build/pages.py 生成的原书页面）存成 pages/<页码>.bin。
// 内容密钥由 npm run vault 存在钥匙串里；浏览器解锁 vault.json 后得到同一把。
import { execFileSync } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { gzipSync } from 'node:zlib'
import { b64, openBytes, unb64 } from '../assets/sync.js'
import { encrypt } from './crypt.mjs'

const [book, dir, ...only] = process.argv.slice(2)
const src = resolve(process.env.INIT_CWD ?? '.', dir), out = join(import.meta.dirname, '../content', book)
const key = unb64(execFileSync('security', ['find-generic-password', '-a', 'learn', '-s', 'learn-content-key', '-w']).toString().trim())
mkdirSync(join(out, 'pages'), { recursive: true })
// 内容没变就不重写：iv 是随机的，重写会让仓库白白变大。
async function put(file, plain) {
  if (existsSync(file)) {
    const old = await openBytes(new Uint8Array(readFileSync(file)).buffer, b64(key)).then(r => r.arrayBuffer()).catch(() => null)
    if (old && Buffer.from(old).equals(Buffer.from(plain))) return false
  }
  const { iv, data } = await encrypt(key, gzipSync(plain, { level: 9 }))
  writeFileSync(file, Buffer.concat([iv, data]))
  return true
}
// 原书页面：目录里的 <页码>.webp 存成 pages/<页码>.bin。
const pages = readdirSync(src).filter(f => /^\d+\.webp$/.test(f))
let wrote = 0
for (const f of pages) wrote += await put(join(out, 'pages', f.replace('.webp', '.bin')), readFileSync(join(src, f)))
if (pages.length) console.log(`原书页面 ${pages.length}，写入 ${wrote}`)
const index = join(out, 'book.json')
const chapters = existsSync(index) ? JSON.parse(readFileSync(index, 'utf8')) : []
for (const f of readdirSync(src).filter(f => /^(ch\d+|app[A-Z])\.html$/.test(f) && (!only.length || only.includes(f.slice(0, -5)))).sort()) {
  const path = f.slice(0, -5), html = readFileSync(join(src, f), 'utf8')
  const title = html.match(/^<h1>(.*?)<\/h1>/)[1]
  const fresh = await put(join(out, `${path}.bin`), Buffer.from(html))
  const old = chapters.find(c => c.path === path)
  old ? old.title = title : chapters.push({ path, title })
  console.log(`${path} ${title} ${html.length}${fresh ? '' : '（没变）'}`)
}
const order = c => (c.path.startsWith('app') ? '1' : '0') + c.path // 附录排在各章后面
chapters.sort((a, b) => order(a) < order(b) ? -1 : 1)
writeFileSync(index, JSON.stringify(chapters, null, 1) + '\n')
