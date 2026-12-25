import assert from 'node:assert/strict'
import { test } from 'node:test'
import { backupPlugin, createBackup } from './index.js'

test('报名字和版本', () => {
  assert.deepEqual(backupPlugin(), { name: 'backup', protocol: '0.1', requires: [], menus: [] })
})
test('取最近一次的结果', async () => {
  const page = createBackup({ api: { get: async path => path, post: async path => path } })
  assert.equal(await page.load(), '/admin/backups')
  assert.equal(await page.now(), '/admin/backups/now')
})
