import './old.js'
import { merge, same, deriveKey, importKey, keyToHash, openVault, openSealed, openBytes, unb64, Remote } from './sync.js'

const BASE = '/learn'
const root = document.documentElement, body = document.body
const $ = (s, e = document) => e.querySelector(s), $$ = (s, e = document) => [...e.querySelectorAll(s)]
const page = body.dataset.page, chapter = body.dataset.id
const ink = () => root.classList.contains('ink')
const store = {
  get(k) { try { return localStorage.getItem(k) } catch { return null } },
  set(k, v) { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v) } catch {} },
}

/* ---- 进度 ---- */
let state = merge({}, {})
const loadLocal = () => { try { state = merge(JSON.parse(store.get('learn.progress') ?? '{}'), state) } catch {} }
const saveLocal = () => { loadLocal(); store.set('learn.progress', JSON.stringify(state)) }
loadLocal()
const isRead = id => state.items[id]?.r === 1

let books
const loadBooks = async () => books ??= await (await fetch(`${BASE}/books.json`)).json()

async function render() {
  const done = $('[data-done]')
  if (done) {
    done.hidden = false
    done.textContent = isRead(chapter) ? '已读完（点击取消）' : '标记为读完'
    done.setAttribute('aria-pressed', isRead(chapter))
  }
  $$('.chapters [data-id]').forEach(li => li.classList.toggle('is-read', isRead(li.dataset.id)))
  const cards = $$('[data-book]')
  if (!cards.length) return dispatchEvent(new Event('learn:relayout'))
  await loadBooks()
  for (const el of cards) {
    const list = books[el.dataset.book], n = list.filter(c => isRead(c.id)).length
    const last = list.find(c => c.id === state.last[el.dataset.book]?.id)
    $('[data-sum]', el).textContent = `读完 ${n} / ${list.length} 章`
    const bar = $('progress', el); if (bar) bar.value = n
    const go = $('[data-resume]', el)
    if (go && (last || n)) {
      // 上次那章已读完时，接着读它后面第一个没读的。
      const from = last ? list.indexOf(last) : 0
      const next = last && !isRead(last.id) ? last : list.slice(from).find(c => !isRead(c.id)) ?? list.find(c => !isRead(c.id))
      go.textContent = next ? `继续：${next.title}` : '全部读完'
      go.href = `${BASE}/${(next ?? list[0]).id}`
    }
  }
  dispatchEvent(new Event('learn:relayout'))
}

/* ---- 解锁：密钥存 IndexedDB，不可导出 ---- */
// 有的浏览器里 IndexedDB 的请求既不成功也不报错，所以限时，否则整页都卡在等密钥。
const idb = (mode, fn) => new Promise((ok, no) => {
  setTimeout(() => no(new Error('IndexedDB 没有响应')), 4000)
  const open = indexedDB.open('learn', 1)
  open.onupgradeneeded = () => open.result.createObjectStore('keys')
  open.onerror = () => no(open.error)
  open.onsuccess = () => {
    try {
      const tx = open.result.transaction('keys', mode), r = fn(tx.objectStore('keys'))
      tx.oncomplete = () => { open.result.close(); ok(r.result) }
      tx.onerror = tx.onabort = () => no(tx.error)
    } catch (e) { no(e) }
  }
})
// IndexedDB 不能用时密钥才放 localStorage：同域脚本本来就能用密钥解开 vault，没有多暴露什么。
const loadKey = async () => {
  const raw = store.get('learn.key')
  return raw ? importKey(unb64(raw)) : idb('readonly', s => s.get('key')).catch(() => null)
}
const saveKey = (key, raw) => idb('readwrite', s => s.put(key, 'key')).then(() => store.set('learn.key', null), () => store.set('learn.key', keyToHash(raw)))
const dropKey = () => { store.set('learn.key', null); return idb('readwrite', s => s.delete('key')).catch(() => {}) }
let vault, remote, secret
const loadVault = async () => {
  const r = await fetch(`${BASE}/vault.json`, { cache: 'no-cache', signal: AbortSignal.timeout(15000) })
  return vault = r.ok ? await r.json() : null
}
async function unlock(key) {
  secret = await openVault(vault, key)
  remote = new Remote(secret)
}
async function restore() {
  const k = location.hash.match(/[#&]k=([\w-]+)/)?.[1]
  const key = k ? await importKey(unb64(k)) : await loadKey()
  if (!key || !await loadVault()) return
  await unlock(key)
  if (k) await saveKey(key, unb64(k))
}

let status = ''
const say = s => { status = s; const el = $('[data-sync-state]'); if (el) el.textContent = s }
let running, again, wantLast = false
// withLast：连「上次读到」也写回去。只打开页面时不写，免得每次打开都产生 commit。
async function sync(withLast = false) {
  if (!remote) return
  wantLast ||= withLast
  if (running) { again = true; return running }
  running = (async () => {
    do {
      again = false
      try {
        const before = state, last = wantLast
        wantLast = false
        state = merge(await remote.sync(state, last), state)
        saveLocal()
        if (!same(before, state)) await render()
        say('已同步。')
      } catch (e) {
        say(/401|403/.test(e.message) ? 'GitHub 拒绝了访问：token 可能已过期，需要重新生成。' : `暂时无法同步（${e.message}），进度已存在本地。`)
      }
    } while (again)
  })()
  await running
  running = null
}

/* ---- 章节页 ---- */
if (page === 'chapter') {
  const touch = () => { state.last[chapter.split('/')[0]] = { id: chapter, t: Date.now() }; saveLocal() }
  touch()
  // 停留一会儿才算在读，免得随手翻章节也提交；墨水屏上只在标记读完时联网写入。
  setTimeout(() => { if (!ink()) sync(true) }, 20000)
  $('[data-done]').addEventListener('click', () => {
    state.items[chapter] = { r: isRead(chapter) ? 0 : 1, t: Date.now() }
    touch(); render(); sync(true)
  })
}

/* ---- 滑动手势 ---- */
// 手指离开时才算一次，方向取位移大的一边；两指缩放、长按选字不算。浏览器自己拿去滚动时会发 touchcancel。
function onSwipe(el, fn) {
  let from
  el.addEventListener('touchstart', e => { from = e.touches.length === 1 ? e.touches[0] : null }, { passive: true })
  el.addEventListener('touchcancel', () => { from = null })
  el.addEventListener('touchend', e => {
    if (!from || !getSelection().isCollapsed) return
    const to = e.changedTouches[0], x = to.clientX - from.clientX, y = to.clientY - from.clientY
    from = null
    if (Math.max(Math.abs(x), Math.abs(y)) < 40) return
    fn(Math.abs(x) > Math.abs(y) ? (x < 0 ? 'left' : 'right') : (y < 0 ? 'up' : 'down'))
  })
}

/* ---- 墨水屏：分栏排版，整页翻 ---- */
const read = $('main.read')
let pageNo, pages = 1
function setupInk() {
  if (!ink() || !read) return
  pageNo = document.createElement('div')
  pageNo.className = 'page-no'
  body.append(pageNo)
  // 读书页照 Kindle 的习惯：顶栏平时收起，点中间才浮在正文上，不重新排版。
  const reading = page === 'chapter' || page === 'text'
  body.classList.toggle('reading', reading)
  const menu = on => { body.classList.toggle('menu', on); if (on) store.set('learn.menu', '1') }
  const step = () => read.clientWidth + parseFloat(getComputedStyle(read).columnGap)
  const at = () => Math.round(read.scrollLeft / step())
  // 总页数每次现算：字体和公式稳定前后，分栏数会变。
  const go = n => {
    measure()
    read.scrollLeft = Math.max(0, Math.min(n, pages - 1)) * step()
    pageNo.textContent = `${at() + 1} / ${pages}${reading && !store.get('learn.menu') ? '　点中间打开菜单' : ''}`
    if (chapter && !$('[data-sealed]')) store.set(`learn.at.${chapter}`, (at() / pages).toFixed(4))
  }
  const measure = () => { pages = Math.max(1, Math.round((read.scrollWidth + parseFloat(getComputedStyle(read).columnGap)) / step())) }
  const fit = () => {
    // 放不下的宽表改成逐行的卡片，每格带上表头。
    for (const t of $$('table', read)) {
      t.classList.remove('stack')
      if (t.offsetWidth <= read.clientWidth + 1) continue
      const heads = $$('thead th', t).map(h => h.textContent)
      $$('tbody tr', t).forEach(tr => [...tr.cells].forEach((c, i) => { c.dataset.th = heads[i] ?? '' }))
      t.classList.add('stack')
    }
    // 字符画不能折行，放不下就缩小。
    for (const pre of $$('pre, .rule', read)) {
      pre.style.fontSize = ''
      const r = pre.clientWidth / pre.scrollWidth
      if (r < 1) pre.style.fontSize = `${Math.floor(parseFloat(getComputedStyle(pre).fontSize) * r * 10) / 10}px`
    }
  }
  const relayout = frac => { fit(); measure(); go(Math.round(frac * pages)) }
  const toAnchor = () => {
    const el = location.hash.length > 1 && document.getElementById(location.hash.slice(1))
    if (!el) return false
    go(Math.floor((el.getBoundingClientRect().left - read.getBoundingClientRect().left + read.scrollLeft + 1) / step()))
    return true
  }
  let started = false
  const start = () => { started = true; relayout(chapter ? Number(store.get(`learn.at.${chapter}`)) || 0 : 0); toAnchor() }
  document.fonts.ready.then(start)
  // 先排一次版让新正文用到的字体开始加载，等它们到了再分页，否则页数和上次位置都不准。
  addEventListener('learn:content', () => { started = false; read.offsetWidth; document.fonts.ready.then(start) })
  const settle = () => requestAnimationFrame(() => dispatchEvent(new Event('learn:relayout')))
  document.readyState === 'complete' ? settle() : addEventListener('load', settle)
  addEventListener('hashchange', toAnchor)
  read.addEventListener('toggle', () => { const n = at(); fit(); measure(); go(n) }, true)
  let w = innerWidth, h = innerHeight
  addEventListener('resize', () => { if (started && (w !== innerWidth || h !== innerHeight)) { const f = at() / pages; w = innerWidth; h = innerHeight; relayout(f) } })
  addEventListener('learn:relayout', () => { if (started) { const n = at(); fit(); measure(); go(n) } })
  addEventListener('click', e => {
    if (e.target.closest('a,button,summary,input,.bar') || !getSelection().isCollapsed) return
    const x = e.clientX / innerWidth
    if (reading && x >= 1 / 3 && x <= 2 / 3) { menu(!body.classList.contains('menu')); return go(at()) }
    menu(false)
    go(at() + (x < 1 / 3 ? -1 : 1))
  })
  onSwipe(body, dir => {
    if (dir === 'left' || dir === 'right') { menu(false); go(at() + (dir === 'left' ? 1 : -1)) }
    else if (reading) { menu(dir === 'down'); go(at()) }
  })
  addEventListener('keydown', e => {
    if (e.target.closest('input')) return
    const d = { ArrowRight: 1, PageDown: 1, ' ': 1, ArrowLeft: -1, PageUp: -1 }[e.key]
    if (d) { e.preventDefault(); menu(false); go(at() + d) }
  })
}

/* ---- 加密的正文 ---- */
let restoreError
async function openPage() {
  const box = $('[data-sealed]')
  if (!box) return
  const state = $('[data-sealed-state]', box)
  if (!secret && restoreError) { state.textContent = `没能解锁（${restoreError.message}），请刷新重试。`; return }
  if (!secret) {
    const a = Object.assign(document.createElement('a'), { href: `${BASE}/settings`, textContent: '输入密码解锁' })
    a.addEventListener('click', () => { try { sessionStorage.setItem('learn.next', location.pathname) } catch {} })
    state.replaceChildren('这一章是加密的。', a)
    return
  }
  state.textContent = '正在打开……'
  try {
    const r = await fetch(box.dataset.sealed, { signal: AbortSignal.timeout(60000) })
    if (!r.ok) throw new Error(r.status)
    // AES-GCM 验证过来源，内容就是自己加密的那一份，可以当 HTML 用。
    const t = document.createElement('template')
    t.innerHTML = await openSealed(await r.arrayBuffer(), secret.cek)
    box.replaceWith(t.content)
    setupPages()
    if (ink()) fitWide()
    dispatchEvent(new Event('learn:content'))
    if (!ink() && location.hash.length > 1) document.getElementById(location.hash.slice(1))?.scrollIntoView()
  } catch (e) { state.textContent = `打不开这一章（${e.message}）。` }
}

/* ---- 对照原书：正文里的页码和「原书」按钮切到那一页的原样图 ---- */
function setupPages() {
  const marks = $$('.pg')
  if (!marks.length) return
  const el = (tag, props, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e }
  const nums = marks.map(m => Number(m.dataset.n)), dir = location.pathname.replace(/[^/]*$/, 'pages/')
  const img = el('img', { alt: '' }), note = el('p', {}), title = el('b', {})
  const btn = (text, fn) => { const b = el('button', { type: 'button', textContent: text }); b.addEventListener('click', fn); return b }
  const prev = btn('‹', () => show(at - 1)), next = btn('›', () => show(at + 1))
  prev.ariaLabel = '上一页'; next.ariaLabel = '下一页'
  const zoom = btn('放大', () => { zoom.textContent = view.classList.toggle('zoom') ? '缩小' : '放大' })
  const view = el('div', { className: 'sheet' }, note, img)
  const box = el('dialog', { className: 'scan', lang: 'zh-CN' }, el('div', { className: 'tools' }, btn('返回', () => box.close()), title, prev, next, zoom), view)
  let at = 0, from = 0, turn = 0, url
  async function show(i) {
    at = i
    const mine = ++turn, n = nums[i]
    title.textContent = `原书第 ${n} 页`
    prev.disabled = i === 0; next.disabled = i === nums.length - 1
    img.hidden = true; note.hidden = false; note.textContent = '正在打开……'
    try {
      const r = await fetch(`${dir}${n}.bin`)
      if (!r.ok) throw new Error(r.status)
      const blob = new Blob([await (await openBytes(await r.arrayBuffer(), secret.cek)).arrayBuffer()], { type: 'image/webp' })
      if (mine !== turn) return
      if (url) URL.revokeObjectURL(url)
      img.src = url = URL.createObjectURL(blob)
      img.alt = title.textContent
      img.hidden = false; note.hidden = true; view.scrollTo(0, 0)
    } catch (e) { if (mine === turn) note.textContent = `打不开这一页（${e.message}）。` }
  }
  const open = i => { from = i; box.showModal(); show(i) }
  // 在原书里翻过页，回来时正文也跟到那一页。
  box.addEventListener('close', () => { turn++; if (at !== from) { location.hash = ''; location.hash = marks[at].id } })
  // 不让墨水屏的点击翻页和按键翻动底下的正文。
  for (const type of ['click', 'touchstart', 'touchend']) box.addEventListener(type, e => e.stopPropagation(), { passive: true })
  // 放大后左右滑是移动画面。
  onSwipe(view, dir => {
    if (view.classList.contains('zoom')) return
    if (dir === 'left' && at < nums.length - 1) show(at + 1)
    if (dir === 'right' && at > 0) show(at - 1)
  })
  box.addEventListener('keydown', e => {
    e.stopPropagation()
    if (e.key === 'ArrowLeft' && at > 0) show(at - 1)
    if (e.key === 'ArrowRight' && at < nums.length - 1) show(at + 1)
  })
  document.body.append(box)
  marks.forEach((m, i) => { m.setAttribute('aria-label', `看原书第 ${nums[i]} 页`); m.addEventListener('click', () => open(i)) })
  const here = () => {
    let i = 0
    marks.forEach((m, k) => { const r = m.getBoundingClientRect(); if (ink() ? r.left < innerWidth : r.top < innerHeight * .4) i = k })
    return i
  }
  const go = el('button', { type: 'button', className: 'to-book', lang: 'zh-CN', textContent: '原书' })
  go.addEventListener('click', () => open(here()))
  ink() ? $('.bar nav:last-child').append(go) : document.body.append(go)
}

// 墨水屏不能横向滑动，太宽的推导树缩小到一屏宽。
function fitWide() {
  for (const e of $$('.rule')) {
    const k = e.clientWidth / e.scrollWidth
    if (k < 1) e.style.fontSize = Math.floor(k * 97) / 100 + 'em'
  }
}

/* ---- 设置 ---- */
// 显示设置不等解锁。模式按钮的点击在 build/head.js 里处理，本脚本没运行也能切换。
function displaySettings() {
  $$('[data-mode]').forEach(b => b.setAttribute('aria-pressed', ink() === (b.dataset.mode === 'ink')))
  const themes = $$('[data-theme-set]')
  const showTheme = () => themes.forEach(b => b.setAttribute('aria-pressed', (store.get('learn.theme') ?? '') === b.dataset.themeSet))
  themes.forEach(b => b.addEventListener('click', () => {
    const t = b.dataset.themeSet
    store.set('learn.theme', t || null)
    root.toggleAttribute('data-theme', !!t)
    if (t) root.dataset.theme = t
    showTheme()
  }))
  showTheme()
  $$('[data-size]').forEach(b => b.addEventListener('click', () => {
    const n = Math.min(1.6, Math.max(0.8, (Number(store.get('learn.size')) || 1) + Number(b.dataset.size) * 0.1)).toFixed(1)
    store.set('learn.size', n); root.style.setProperty('--size', n); dispatchEvent(new Event('learn:relayout'))
  }))
}
async function settings() {
  const form = $('[data-unlock]'), lock = $('[data-lock]')
  const show = () => {
    form.hidden = !vault || !!remote; lock.hidden = !remote
    if (vaultError) say(`读不到同步设置（${vaultError.message}），请刷新重试。`)
    else if (!vault) say('还没有设置同步，进度只存在这台设备上。')
    else if (!remote) say('输入密码后，这台设备会同步进度，并能打开加密的资料。')
    else if (!status) say('已解锁，正在同步……')
    dispatchEvent(new Event('learn:relayout'))
  }
  form.addEventListener('submit', async e => {
    e.preventDefault()
    say('正在解锁……')
    try {
      const raw = await deriveKey(vault, form.p.value), key = await importKey(raw)
      await unlock(key)
      await saveKey(key, raw)
      form.reset()
      if (ink()) { $('[data-pin]').hidden = false; $('[data-pin-link]').href = `${BASE}/#ink&k=${keyToHash(raw)}` }
      let next
      try { next = sessionStorage.getItem('learn.next'); sessionStorage.removeItem('learn.next') } catch {}
      if (next?.startsWith(`${BASE}/`) && !ink()) return location.assign(next)
      show(); await sync()
    } catch { say('密码不对。') }
  })
  lock.addEventListener('click', async () => {
    await dropKey(); remote = secret = null; status = ''; show()
  })
  let vaultError
  if (!vault) await loadVault().catch(e => { vaultError = e })
  show()
  if (!form.hidden && matchMedia('(hover: hover)').matches && !ink()) form.p.focus()
}

/* ---- 搜索 ---- */
async function searchPage() {
  const q = $('[data-q]'), out = $('[data-results]')
  const pf = await import(`${BASE}/pagefind/pagefind.js`)
  let turn = 0
  const run = async () => {
    const mine = ++turn, r = await pf.search(q.value.trim())
    const hits = await Promise.all((r?.results ?? []).slice(0, 20).map(x => x.data()))
    if (mine !== turn) return
    out.replaceChildren(...hits.map(h => {
      const li = document.createElement('li'), a = document.createElement('a'), p = document.createElement('p')
      a.href = h.url.replace(/\.html$/, ''); a.textContent = h.meta.title
      p.innerHTML = h.excerpt // 来自构建时的公开正文，不含进度等外部数据
      li.append(a, p); return li
    }))
    if (!hits.length && q.value.trim()) out.replaceChildren(Object.assign(document.createElement('li'), { textContent: '没有找到。' }))
  }
  let timer
  q.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(run, 200) })
}

// 不用顶层 await：旧内核不认识。
async function main() {
  setupInk()
  render()
  if (page === 'search') searchPage()
  if (page === 'settings') displaySettings()
  await restore().catch(e => { restoreError = e })
  openPage()
  if (page === 'settings') settings()
  sync()
  addEventListener('online', () => sync())
  addEventListener('pageshow', e => { if (e.persisted) { loadLocal(); render(); sync() } })
}
main()
