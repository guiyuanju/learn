// 在自己的终端里运行：npm run vault。读入 GitHub token 和密码，写出可以公开的 vault.json。
import { execFileSync } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import { Writable } from 'node:stream'
import { b64, Remote } from '../assets/sync.js'
import { makePassword, makeVault } from './crypt.mjs'

const REPO = 'guiyuanju/learn-data'
const KEYCHAIN = ['-a', 'learn', '-s', 'learn-content-key']
if (!process.stdin.isTTY) throw new Error('请在终端里直接运行')

const rl = createInterface({ input: process.stdin, output: new Writable({ write: (d, e, cb) => cb() }), terminal: true })
const ask = q => new Promise(ok => { process.stdout.write(q); rl.question('', a => { process.stdout.write('\n'); ok(a.trim()) }) })

const token = await ask('GitHub token（输入不显示）：')
await new Remote({ repo: REPO, token }).pull().catch(e => { console.error(`token 不能读取 ${REPO}：${e.message}`); process.exit(1) })
let pass = await ask('密码（直接回车则自动生成）：')
if (!pass) {
  pass = makePassword()
  console.log(`\n新密码：${pass}\n请现在存进密码管理器，之后不会再显示。\n`)
} else if (pass.length < 16) { console.error('太短：密文是公开的，至少 16 个字符。'); process.exit(1) }
rl.close()

let cek
try { cek = execFileSync('security', ['find-generic-password', ...KEYCHAIN, '-w'], { stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim() } catch {
  cek = b64(randomBytes(32))
  execFileSync('security', ['add-generic-password', ...KEYCHAIN, '-w', cek])
}
writeFileSync(join(import.meta.dirname, '../vault.json'), JSON.stringify(await makeVault(pass, { cek, token, repo: REPO })) + '\n')
console.log('已写入 vault.json，可以提交。')
