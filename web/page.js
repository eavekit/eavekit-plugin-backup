// 现成的备份页，在后台安装时由插件管理加载。站点也可以不用它，照 index.js 自己写
import { h } from 'vue'
import { backupPlugin, createBackup } from './index.js'
import { ago, inZone, page, size, stamp, t } from './parts.js'
import { words } from './text.js'

// 从来没往别处传过
const alone = j => j.job === 'send-backups' && !j.at

export const createPage = host => {
  inZone(host)
  const backup = createBackup(host)
  const load = async ({ s }) => { s.got = await backup.load() }
  const now = k => async () => { await backup.now(); await load(k); k.say(t('asked')) }
  const state = j => alone(j) ? h('small', { class: 'bad' }, t('alone')) : j.ok === false ? h('small', { class: 'bad' }, t('failed', { why: j.text })) : j.late ? h('small', { class: 'bad' }, t('late')) : j.text
  return page('backup', () => t('page.title'), {
    state: { got: null }, load, fresh: true,
    view: k => {
      const { jobs, items, disk, asked, can_ask: can } = k.s.got
      return [
        h('ul', jobs.map(j => k.row(j.job, j.name, [j.at ? ago(j.at) : !alone(j) && t('never'), state(j)]))),
        h('p', t('disk', { free: size(disk.free), total: size(disk.total) })),
        can && host.can('backup:run') && h('div', { class: 'acts' }, asked ? h('span', { class: 'none' }, t('waiting')) : k.main(t('now'), now(k))),
        h('h3', t('list')),
        items.length ? h('ul', items.map(x => k.row(x.name, stamp(x.at), [
          [size(x.size), x.before && t('before'), x.checked && t('checked'), x.sent === true && t('sent'), x.sent === false && t('unsent')].filter(Boolean).join(t('sep')),
          x.bad && h('small', { class: 'bad' }, t('unreadable'))
        ]))) : k.none(t('none'))
      ]
    }
  })
}

/** 上次备份怎样，放在首页、侧边栏这些地方。放在顶栏是一个按钮，不能备或正在等的时候不出现 */
export const createLast = host => {
  inZone(host)
  const backup = createBackup(host)
  const load = async ({ s }) => { s.got = await backup.load() }
  const now = k => async () => { await backup.now(); await load(k); if (host.say) host.say(t('asked')); else if (!k.strip) k.say(t('asked')) }
  return page('backup', () => t('last.title'), {
    small: true, state: { got: null }, load, fresh: true, again: () => host.changed?.('/admin/backups'),
    view: k => {
      const { items, jobs, disk, asked, can_ask: can } = k.s.got, may = can && host.can('backup:run') && !asked
      if (k.strip) return may && k.act(t('now'), now(k))
      const bad = jobs.find(j => j.ok === false || j.late), good = items.find(x => !x.bad)
      return [
        h('p', [good ? [ago(good.at), size(good.size)].join(t('sep')) : t('none'), h('small', t('free', { free: size(disk.free) }))]),
        bad && h('p', { class: 'bad' }, bad.ok === false ? t('bad', { name: bad.name, why: bad.text }) : t('bad.late', { name: bad.name })),
        h('div', { class: 'acts' }, [may ? k.act(t('now'), now(k)) : asked && h('span', { class: 'none' }, t('waiting')), host.go && k.button(t('all'), () => { k.shut(); host.go('/backups') })])
      ]
    }
  })
}

// title 给旧版框架看，新版用 label，跟着语言变
export default host => backupPlugin({
  blocks: [
    { id: 'all', path: '/backups', title: '备份', label: () => words(host)('page.title'), // i18n: 旧版框架只认 title
      component: createPage(host), fits: ['page', 'settings'], perm: 'backup:read' },
    { id: 'last', title: '上次备份', label: () => words(host)('last.title'), // i18n: 同上
      component: createLast(host), fits: ['home', 'side', 'dialog', 'top'], at: ['home'], perm: 'backup:read', order: 70 }
  ]
})
