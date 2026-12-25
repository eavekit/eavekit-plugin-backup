import assert from 'node:assert/strict'
import { register } from 'node:module'
import { test } from 'node:test'

// 检查时不装 eavekit-web，给最小的替身。认不认得由框架那边拿真的再查一遍
const stub = 'data:text/javascript,' + encodeURIComponent('export const definePlugin = x => x')
register('data:text/javascript,' + encodeURIComponent(`export const resolve = (name, at, next) => name === 'eavekit-web' ? { url: ${JSON.stringify(stub)}, shortCircuit: true } : next(name, at)`))
const { backupPlugin, createBackup } = await import('./index.js')

test('报名字和版本', () => {
  assert.deepEqual(backupPlugin(), { name: 'backup', protocol: '0.1', blocks: [] })
})
test('取最近一次的结果', async () => {
  const page = createBackup({ api: { get: async path => path, post: async path => path } })
  assert.equal(await page.load(), '/admin/backups')
  assert.equal(await page.now(), '/admin/backups/now')
})
