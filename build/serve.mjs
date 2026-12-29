// 本地预览；和 GitHub Pages 一样，/a/b 会找 /a/b.html。
import { createServer } from 'node:http'
import { readFile } from 'node:fs/promises'
import { extname, join, normalize } from 'node:path'

const DIST = join(import.meta.dirname, '../dist')
const TYPES = { '.html': 'text/html; charset=utf-8', '.css': 'text/css', '.js': 'text/javascript', '.json': 'application/json', '.svg': 'image/svg+xml', '.woff2': 'font/woff2' }
const port = Number(process.env.PORT ?? 4173)
createServer(async (req, res) => {
  let p = normalize(decodeURIComponent(new URL(req.url, 'http://x').pathname))
  if (!p.startsWith('/learn/')) return res.writeHead(302, { location: '/learn/' }).end()
  p = p.slice('/learn'.length)
  if (p.endsWith('/')) p += 'index.html'
  for (const f of [p, `${p}.html`]) {
    try {
      const body = await readFile(join(DIST, f))
      return res.writeHead(200, { 'content-type': TYPES[extname(f)] ?? 'application/octet-stream' }).end(body)
    } catch {}
  }
  res.writeHead(404, { 'content-type': TYPES['.html'] }).end(await readFile(join(DIST, '404.html')))
}).listen(port, '127.0.0.1', () => console.log(`http://localhost:${port}/learn/`))
