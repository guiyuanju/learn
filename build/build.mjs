// 把 content/ 生成为 dist/ 里的静态页面。正文不依赖 JS；assets/app.js 只加进度、墨水屏翻页和解锁。
import { cpSync, existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { createHash } from 'node:crypto'
import MarkdownIt from 'markdown-it'
import container from 'markdown-it-container'
import mathjax from 'markdown-it-mathjax3'

const ROOT = join(import.meta.dirname, '..')
const DIST = join(ROOT, 'dist')
export const BASE = '/learn'
const read = p => readFileSync(join(ROOT, p), 'utf8')
const esc = s => s.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c])

// 难度用文字：黑白屏上三种颜色的圆点无法区分。
const LEVELS = { '🟢': '入门', '🟡': '进阶', '🔴': '深入' }
const levels = s => s.replace(/(🟢|🟡|🔴)( ?(入门|进阶|深入))?/gu, (_, e) => LEVELS[e])
const splitLevel = s => {
  const m = s.match(/^(.*?)\s*(🟢|🟡|🔴)?\s*$/u)
  return { title: m[1], level: m[2] ? LEVELS[m[2]] : '' }
}

function markdown(book) {
  const md = new MarkdownIt({ html: true, linkify: true }).use(mathjax)
  for (const [type, label] of [['tip', '提示'], ['info', '说明'], ['warning', '注意']]) {
    md.use(container, type, {
      render: (t, i) => t[i].nesting === 1
        ? `<aside class="box ${type}"><p class="box-title">${esc(t[i].info.trim().slice(type.length).trim() || label)}</p>\n`
        : '</aside>\n',
    })
  }
  md.use(container, 'details', {
    render: (t, i) => t[i].nesting === 1
      ? `<details class="box"><summary>${esc(t[i].info.trim().slice(7).trim() || '展开')}</summary>\n` : '</details>\n',
  })
  md.renderer.rules.table_open = () => '<div class="table"><table>\n'
  md.renderer.rules.table_close = () => '</table></div>\n'
  md.renderer.rules.heading_open = (t, i, o, env) => {
    const tag = t[i].tag
    if (tag === 'h1') return '<h1>'
    const text = t[i + 1].children.filter(c => c.type === 'text' || c.type === 'code_inline').map(c => c.content).join('')
    const id = `s${env.toc.length + 1}`
    env.toc.push({ id, tag, text })
    return `<${tag} id="${id}">`
  }
  md.renderer.rules.link_open = (t, i, o, env, self) => {
    const href = t[i].attrGet('href')
    if (href.startsWith('/')) {
      env.links.push(href)
      t[i].attrSet('href', `${BASE}/${book}${href}`)
    }
    return self.renderToken(t, i, o)
  }
  return md
}

function parseOutline(book) {
  const parts = []
  for (const line of read(`content/${book}/outline.md`).split('\n')) {
    let m
    if ((m = line.match(/^## (.+)$/))) parts.push({ title: m[1], items: [] })
    else if ((m = line.match(/^### \[(.+?)\]\(\/([^)]+)\)\s*(\S*)/)))
      parts.at(-1).items.push({ path: m[2], title: m[1], level: LEVELS[m[3]] ?? '', extra: !m[3] }) // 附录没有难度标记，不计入进度
  }
  return parts.filter(p => p.items.length)
}

const asset = {}
function assets() {
  mkdirSync(join(DIST, 'assets'), { recursive: true })
  cpSync(join(ROOT, 'assets/fonts'), join(DIST, 'assets/fonts'), { recursive: true })
  const digest = b => createHash('sha256').update(b).digest('hex').slice(0, 8)
  const sync = digest(readFileSync(join(ROOT, 'assets/sync.js')))
  for (const f of readdirSync(join(ROOT, 'assets')).filter(f => f !== 'fonts')) {
    let body = readFileSync(join(ROOT, 'assets', f))
    // import 也要带版本号：新的 app.js 配上缓存里旧的 sync.js，整个脚本都不会执行。
    if (f === 'app.js') {
      const text = body.toString()
      body = text.replace("'./sync.js'", `'./sync.js?v=${sync}'`)
      if (body === text) throw new Error('app.js 里没找到 ./sync.js 的 import')
    }
    asset[f] = `${BASE}/assets/${f}?v=${digest(body)}`
    writeFileSync(join(DIST, 'assets', f), body)
  }
}

function page(path, { title, body, attrs = '', index = false }) {
  const html = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="color-scheme" content="light dark">
<title>${esc(title)}</title>
<link rel="icon" href="data:,">
<script>${read('build/head.js').trim()}</script>
<link rel="stylesheet" href="${asset['style.css']}">
<script type="module" src="${asset['app.js']}"></script>
</head>
<body ${attrs}>
${index ? body.replace('<main', '<main data-pagefind-body') : body}
</body>
</html>
`
  const out = join(DIST, `${path}.html`)
  mkdirSync(dirname(out), { recursive: true })
  writeFileSync(out, html)
}

const bar = (left, right = '') => `<header class="bar"><nav>${left}</nav><nav>${right}<a href="${BASE}/settings">设置</a></nav></header>`
const home = `<a href="${BASE}/">学习</a>`
const search = `<a class="no-ink" href="${BASE}/search">搜索</a>`

const link = (book, c, cls, label) => c ? `<a class="${cls}" href="${BASE}/${book.id}/${c.path}"><small>${label}</small>${esc(c.title)}</a>` : '<span></span>'
const footer = (book, chapters, i) => `<footer class="end">
<button type="button" class="done" data-done hidden>标记为读完</button>
<nav class="around">${link(book, chapters[i - 1], 'prev', '上一章')}${link(book, chapters[i + 1], 'next', '下一章')}</nav>
</footer>`
const bookBar = book => bar(`${home}<a href="${BASE}/${book.id}/">${esc(book.title)}</a>`, search)

// 有版权的书：仓库里只有密文，页面是空壳，由 app.js 解锁后填入正文。
function buildSealed(book) {
  const dir = join(ROOT, 'content', book.id)
  const stray = readdirSync(dir).filter(f => !['book.json', 'pages'].includes(f) && !f.endsWith('.bin'))
    .concat(existsSync(join(dir, 'pages')) ? readdirSync(join(dir, 'pages')).filter(f => !/^\d+\.bin$/.test(f)) : [])
  if (stray.length) throw new Error(`content/${book.id} 只能放密文，多了：${stray}`)
  if (existsSync(join(dir, 'pages'))) cpSync(join(dir, 'pages'), join(DIST, book.id, 'pages'), { recursive: true })
  const all = JSON.parse(read(`content/${book.id}/book.json`))
  const chapters = all.filter(c => !c.path.startsWith('app')) // 附录不计入进度
  all.forEach(c => {
    const i = chapters.indexOf(c)
    page(`${book.id}/${c.path}`, {
      title: `${c.title} | ${book.title}`,
      attrs: i < 0 ? 'data-page="text"' : `data-page="chapter" data-id="${book.id}/${c.path}"`,
      body: `${bookBar(book)}
<main class="read" lang="en">
<div data-sealed="${BASE}/${book.id}/${c.path}.bin"><h1>${esc(c.title)}</h1>
<p lang="zh-CN" data-sealed-state><noscript>这一章是加密的，需要 JavaScript 才能打开。</noscript><span class="needs-js">正在打开……如果一直停在这里，请刷新页面。</span></p></div>
${i < 0 ? '' : footer(book, chapters, i).replace('<footer', '<footer lang="zh-CN"')}
</main>`,
    })
    cpSync(join(dir, `${c.path}.bin`), join(DIST, book.id, `${c.path}.bin`))
  })
  page(`${book.id}/index`, {
    title: book.title,
    attrs: `data-page="book" data-book="${book.id}"`,
    body: `${bar(home, search)}
<main class="read">
<h1>${esc(book.title)}</h1>
<p>${esc(book.note)}</p>
<p class="sum" data-sum></p>
<ul class="chapters">${all.map(c => `<li${chapters.includes(c) ? ` data-id="${book.id}/${c.path}"` : ''}><a href="${BASE}/${book.id}/${c.path}">${esc(c.title)}</a></li>`).join('\n')}</ul>
</main>`,
  })
  return { ...book, chapters: chapters.map(c => ({ id: `${book.id}/${c.path}`, title: c.title })) }
}

function buildBook(book) {
  if (book.sealed) return buildSealed(book)
  const md = markdown(book.id)
  const parts = parseOutline(book.id)
  const chapters = parts.flatMap(p => p.items).filter(c => !c.extra)
  const pages = readdirSync(join(ROOT, 'content', book.id), { recursive: true }).filter(f => f.endsWith('.md')).map(f => f.slice(0, -3))
  const dead = []
  for (const p of pages) {
    const env = { toc: [], links: [] }
    let src = read(`content/${book.id}/${p}.md`)
    const h1 = splitLevel(src.match(/^# (.+)$/m)[1])
    src = levels(src.replace(/^# .+$/m, `# ${h1.title}`))
    const html = md.render(src, env)
    for (const l of env.links) if (!pages.includes(l.slice(1).split('#')[0])) dead.push(`${p}: ${l}`)
    const i = chapters.findIndex(c => c.path === p)
    const toc = env.toc.filter(t => t.tag === 'h2')
    const foot = i < 0 ? '' : footer(book, chapters, i)
    page(`${book.id}/${p}`, {
      title: `${h1.title} | ${book.title}`,
      index: true,
      attrs: i < 0 ? 'data-page="text"' : `data-page="chapter" data-id="${book.id}/${p}"`,
      body: `${bookBar(book)}
<main class="read">
${html.replace('<h1>', `<h1 data-pagefind-meta="title:${esc(h1.title)}">`).replace('</h1>', `${h1.level ? `<span class="level">${h1.level}</span>` : ''}</h1>${toc.length > 2 ? `
<details class="toc" data-pagefind-ignore><summary>本页内容</summary><ul>${toc.map(t => `<li><a href="#${t.id}">${esc(t.text)}</a></li>`).join('')}</ul></details>` : ''}`)}
${foot}
</main>`,
    })
  }
  if (dead.length) throw new Error(`死链：\n${dead.join('\n')}`)
  const missing = chapters.filter(c => !pages.includes(c.path))
  if (missing.length) throw new Error(`目录里有、但没有文件（先运行 npm run sync）：${missing.map(c => c.path)}`)

  page(`${book.id}/index`, {
    title: book.title,
    attrs: `data-page="book" data-book="${book.id}"`,
    body: `${bar(home, search)}
<main class="read">
<h1>${esc(book.title)}</h1>
<p>${esc(book.note)}</p>
<p class="sum" data-sum></p>
<p><a href="${BASE}/${book.id}/guide">阅读指南</a>　<a href="${BASE}/${book.id}/outline">详细目录</a></p>
${parts.map(p => `<h2>${esc(p.title)}</h2>
<ul class="chapters">${p.items.map(c => `<li${c.extra ? '' : ` data-id="${book.id}/${c.path}"`}><a href="${BASE}/${book.id}/${c.path}">${esc(c.title)}</a>${c.level ? `<span class="level">${c.level}</span>` : ''}</li>`).join('\n')}</ul>`).join('\n')}
</main>`,
  })
  return { ...book, chapters: chapters.map(c => ({ id: `${book.id}/${c.path}`, title: c.title })) }
}

rmSync(DIST, { recursive: true, force: true })
assets()
const topics = JSON.parse(read('topics.json')).map(t => ({ ...t, books: t.books.map(buildBook) }))
writeFileSync(join(DIST, 'books.json'), JSON.stringify(Object.fromEntries(topics.flatMap(t => t.books).map(b => [b.id, b.chapters]))))
if (existsSync(join(ROOT, 'vault.json'))) cpSync(join(ROOT, 'vault.json'), join(DIST, 'vault.json'))

page('index', {
  title: '学习',
  attrs: 'data-page="home"',
  body: `${bar('<b>学习</b>', search)}
<main class="read home">
${topics.map(t => `<section><h2>${esc(t.title)}</h2>
${t.books.map(b => `<div class="book" data-book="${b.id}">
<a class="book-title" href="${BASE}/${b.id}/">${esc(b.title)}</a>
<p>${esc(b.note)}</p>
<progress max="${b.chapters.length}" value="0" aria-label="${esc(b.title)}的进度"></progress>
<p class="sum" data-sum>${b.chapters.length} 章</p>
<p><a class="resume" data-resume href="${BASE}/${b.chapters[0].id}">开始阅读</a></p>
</div>`).join('\n') || '<p class="empty">还没有资料</p>'}
</section>`).join('\n')}
</main>`,
})

page('search', {
  title: '搜索',
  attrs: 'data-page="search"',
  body: `${bar(home)}
<main class="read"><h1>搜索</h1>
<input type="search" data-q placeholder="输入关键词" aria-label="关键词" autofocus>
<ol class="results" data-results></ol></main>`,
})

page('settings', {
  title: '设置',
  attrs: 'data-page="settings"',
  body: `${bar(home)}
<main class="read"><h1>设置</h1>
<h2>显示</h2>
<p><button type="button" data-mode="">普通</button> <button type="button" data-mode="ink">墨水屏</button></p>
<p class="no-ink">颜色　<button type="button" data-theme-set="">跟随系统</button> <button type="button" data-theme-set="light">浅色</button> <button type="button" data-theme-set="dark">深色</button></p>
<p>字号　<button type="button" data-size="-1">小一点</button> <button type="button" data-size="1">大一点</button></p>
<h2>同步</h2>
<p data-sync-state><noscript>需要 JavaScript。</noscript><span class="needs-js">正在读取……</span></p>
<form data-unlock hidden><input class="offscreen" type="text" id="username" name="username" autocomplete="username" value="learn" readonly tabindex="-1" aria-hidden="true"><input type="password" id="password" name="p" autocomplete="current-password" autocapitalize="off" aria-label="密码" placeholder="密码"> <button>解锁</button></form>
<p><button type="button" data-lock hidden>在这台设备上锁定</button></p>
<div data-pin hidden><h2>固定到 Kindle 主屏幕</h2>
<p>打开下面的链接，再用浏览器菜单把页面固定到主屏幕。以后从那里进入，不用再输密码。链接里带有密钥，不要发给别人。</p>
<p><a data-pin-link href="${BASE}/#ink">墨水屏入口</a></p></div>
</main>`,
})
page('404', { title: '没有这个页面', attrs: '', body: `${bar(home)}<main class="read"><h1>没有这个页面</h1><p><a href="${BASE}/">回到首页</a></p></main>` })
console.log(`${topics.flatMap(t => t.books).length} books, ${topics.flatMap(t => t.books).flatMap(b => b.chapters).length} chapters`)
