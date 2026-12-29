# learn

个人学习入口，静态站：https://guiyuanju.github.io/learn/ 。领域、章节和阅读进度都在这里，没有后端。

## 结构

- `topics.json`：领域和其中的书，手改。
- `content/<书 id>/`：正文 Markdown。`outline.md` 是这本书唯一的目录来源，章节行的格式是 `### [第N章 标题](/partXX/chYY) 难度`，没有难度标记的行（附录）不计入进度。
- `build/build.mjs`：把 `content/` 生成为 `dist/`；有死链或目录里有缺文件的章节就报错。支持的写法：标准 Markdown、`::: tip|info|warning|details`、`$...$` 公式。
- `assets/app.js`、`assets/sync.js`、`assets/old.js`、`assets/style.css`：前端，不用框架。
- `build/tapl.py`：把 TAPL 的 PDF 按坐标和字体转成可重排的 HTML，输出只能放仓库外（`../refs/tapl/html`）；`npm run seal -- tapl ../refs/tapl/html ch09` 加密成 `content/tapl/ch09.bin`，内容密钥在本机钥匙串（`learn-content-key`）。
- `build/pages.py`：把原书每页画成 WebP（输出 `../refs/tapl/pages`，文件名是书上印的页码），同样用 `npm run seal -- tapl ../refs/tapl/pages` 加密成 `content/tapl/pages/<页码>.bin`。正文里的 `.pg` 按钮标出原书换页的位置，点它或「原书」按钮切到那一页；转换可能有错，以原书页面为准。
- `topics.json` 里 `"sealed": true` 的书，`content/<书 id>/` 只有密文（含 `pages/`）和章标题，页面是空壳，解锁后由 `app.js` 填入正文。
- `build/vault.mjs`：把 GitHub token 和内容密钥用密码加密成 `vault.json`，只由用户在自己的终端里运行。
- 推送到 `main` 后由 `.github/workflows/deploy.yml` 测试、构建、发布。

## 命令

`npm run dev` 本地预览，`npm run build` 构建，`npm test` 测试同步和加密，`npm run sync` 为 `outline.md` 里的新章节建占位文件。

## 约束

- 仓库是公开的：明文的 token、密码和有版权的正文不能提交，历史里也不行。加密过的 `vault.json` 可以提交。
- 正文页面不依赖 JS。用户的 Kindle 上，浏览器内核早于 Chromium 80（2026-12-29 实测：不认识 `?.`，报错和 Chromium 75 一致；拆固件 5.20.3 得到的 Chromium 144 与真机不符），所以脚本由 esbuild 打包成 chrome75 语法，缺的接口补在 `assets/old.js`，样式的退路写在 `.old` 下，改前端后用 Chromium 75 测。没有 WebAssembly 可用，按屏幕分辨率算约 632 px 宽；浏览器标识里没有 Kindle，所以墨水屏模式靠网址 `#ink` 或设置页打开，不自动识别。
- Kindle 关掉浏览器后本地数据是否保留没有确认，所以密钥可以放在网址 `#ink&k=` 里，靠「固定到主屏幕」保存。
- 墨水屏模式的点击：左、右各三分之一翻页；读书页（`chapter`、`text`）点中间弹出或收起顶栏，顶栏浮在正文上，不改变分页。左右滑翻页，读书页下滑、上滑开关顶栏。
- 页面不能无限期等 IndexedDB 或网络：等密钥时卡住会让设置按钮和加密正文一起失效，所以都有时限，失败要显示原因。IndexedDB 不能用时密钥退到 localStorage。模式按钮在 `build/head.js` 里处理，不依赖 `app.js`。
- 进度存在 private 仓库 `learn-data` 的 `progress.json`，每章一条、较新的优先。远端内容当不可信数据处理：只接受 `sync.js` 里 `merge` 认识的字段，不当 HTML 渲染。
- 页面不引第三方脚本：同域的脚本能读到解锁后的 token。

## 投资的世界（`content/investment/`）

面向初学者的中文投资书，55 章和附录 A–D 都已完成并审阅过。撰写、审阅、修复章节用 `write-chapters` skill；写作前必读 `content/investment/guide.md`。

- 读者生活在日本、读中文；日中美三个市场都覆盖，日本优先。
- 概念正确第一：所有数字用 python3 重算；2024 年以后的数据和不确定的事实必须联网核实。
