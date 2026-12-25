// 现成的备份页，在后台安装时由插件管理加载。站点也可以不用它，照 index.js 自己写
import { h } from 'vue'
import { definePlugin } from 'eavekit-web'
import { backupPlugin, createBackup } from './index.js'
import { ago, page, size, stamp } from './parts.js'

// 从来没往别处传过
const alone = j => j.job === 'send-backups' && !j.at

export const createPage = host => {
  const backup = createBackup(host)
  const load = async ({ s }) => { s.got = await backup.load() }
  const now = k => async () => { await backup.now(); await load(k); k.say('记下了，服务器过一会儿就备') }
  const state = j => alone(j) ? h('small', { class: 'bad' }, '还没有异地备份，服务器坏了会和数据一起没') : j.ok === false ? h('small', { class: 'bad' }, `没成：${j.text}`) : j.late ? h('small', { class: 'bad' }, '太久没跑了，看看服务器上的定时任务') : j.text
  return page('backup', '备份', {
    state: { got: null }, load, fresh: true,
    view: k => {
      const { jobs, items, disk, asked, can_ask: can } = k.s.got
      return [
        h('ul', jobs.map(j => k.row(j.job, j.name, [j.at ? ago(j.at) : !alone(j) && '还没跑过', state(j)]))),
        h('p', `硬盘还剩 ${size(disk.free)}，一共 ${size(disk.total)}`),
        can && host.can('backup:run') && h('div', { class: 'acts' }, asked ? h('span', { class: 'none' }, '正等着服务器来备') : k.main('现在备一次', now(k))),
        h('h3', '有哪些备份'),
        items.length ? h('ul', items.map(x => k.row(x.name, stamp(x.at), [
          [size(x.size), x.before && '升级前留的', x.checked && '演练恢复过', x.sent === true && '异地也有', x.sent === false && '还没传到异地'].filter(Boolean).join('，'),
          x.bad && h('small', { class: 'bad' }, '这份读不出来')
        ]))) : k.none('还没有备份')
      ]
    }
  })
}

/** 上次备份怎样，放在首页、侧边栏这些地方。放在顶栏是一个按钮，不能备或正在等的时候不出现 */
export const createLast = host => {
  const backup = createBackup(host)
  const load = async ({ s }) => { s.got = await backup.load() }
  const now = k => async () => { await backup.now(); await load(k); if (host.say) host.say('记下了，服务器过一会儿就备'); else if (!k.strip) k.say('记下了，服务器过一会儿就备') }
  return page('backup', '上次备份', {
    small: true, state: { got: null }, load, fresh: true, again: () => host.changed?.('/admin/backups'),
    view: k => {
      const { items, jobs, disk, asked, can_ask: can } = k.s.got, may = can && host.can('backup:run') && !asked
      if (k.strip) return may && k.act('现在备一次', now(k))
      const bad = jobs.find(j => j.ok === false || j.late), good = items.find(x => !x.bad)
      return [
        h('p', [good ? `${ago(good.at)}，${size(good.size)}` : '还没有备份', h('small', `硬盘还剩 ${size(disk.free)}`)]),
        bad && h('p', { class: 'bad' }, bad.ok === false ? `${bad.name}没成：${bad.text}` : `${bad.name}太久没跑了`),
        h('div', { class: 'acts' }, [may ? k.act('现在备一次', now(k)) : asked && h('span', { class: 'none' }, '正等着服务器来备'), host.go && k.button('看全部', () => { k.shut(); host.go('/backups') })])
      ]
    }
  })
}

export default host => definePlugin({
  ...backupPlugin({ menus: [{ path: '/backups', title: '备份', component: createPage(host) }] }),
  blocks: [
    { id: 'all', path: '/backups', fits: ['page', 'settings'], perm: 'backup:read' },
    { id: 'last', title: '上次备份', component: createLast(host), fits: ['home', 'side', 'dialog', 'top'], at: ['home'], perm: 'backup:read', order: 70 }
  ]
})
