// 旧内核（Kindle 上实测早于 Chromium 80）缺的接口。语法由 esbuild 转换，见 build/build.mjs。
Element.prototype.replaceChildren ??= function (...kids) { this.textContent = ''; this.append(...kids) }
Array.prototype.at ??= function (i) { return this[i < 0 ? this.length + i : i] }
AbortSignal.timeout ??= ms => { const c = new AbortController(); setTimeout(() => c.abort(), ms); return c.signal }
