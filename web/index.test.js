import assert from 'node:assert/strict'
import { test } from 'node:test'
import { backupPlugin } from './index.js'

test('报名字和版本', () => {
  assert.deepEqual(backupPlugin(), { name: 'backup', protocol: '0.1', requires: [], menus: [] })
})
