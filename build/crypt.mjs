// 与 assets/sync.js 的解密对应。密码只保护 vault（内容密钥 + GitHub token），正文用内容密钥加密，换密码不用重新加密正文。
import { webcrypto as c, randomBytes, randomInt } from 'node:crypto'
import { b64, deriveKey } from '../assets/sync.js'

export async function encrypt(raw, plain) {
  const iv = randomBytes(12)
  const key = await c.subtle.importKey('raw', raw, 'AES-GCM', false, ['encrypt'])
  return { iv, data: new Uint8Array(await c.subtle.encrypt({ name: 'AES-GCM', iv }, key, plain)) }
}
export async function makeVault(pass, secret, iter = 1_000_000) {
  const head = { salt: b64(randomBytes(16)), iter }
  const { iv, data } = await encrypt(await deriveKey(head, pass), new TextEncoder().encode(JSON.stringify(secret)))
  return { ...head, iv: b64(iv), data: b64(data) }
}
// 约 99 位随机量，去掉易混的 i l o 0 1，方便在 Kindle 上输入。
export const makePassword = () => Array.from({ length: 4 }, () =>
  Array.from({ length: 5 }, () => 'abcdefghjkmnpqrstuvwxyz23456789'[randomInt(31)]).join('')).join('-')
