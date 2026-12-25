// 现成的备份页，在后台安装时由插件管理加载。站点也可以不用它，照 index.js 自己写
import { h } from 'vue'
import { definePlugin } from 'eavekit-web'
import { backupPlugin, createBackup } from './index.js'
import { ago, page, size, stamp } from './parts.js'

export const createPage = host => {
  const backup = createBackup(host)
  const load = async ({ s }) => { s.got = await backup.load() }
  const now = k => async () => { await backup.now(); await load(k); k.say('记下了，服务器过一会儿就备') }
  const state = j => j.ok === false ? h('small', { class: 'bad' }, `没成：${j.text}`) : j.late ? h('small', { class: 'bad' }, '太久没跑了，看看服务器上的定时任务') : j.text
  return page('backup', '备份', {
    state: { got: null }, load, fresh: true,
    view: k => {
      const { jobs, items, disk, asked, can_ask: can } = k.s.got
      return [
        h('ul', jobs.map(j => k.row(j.job, j.name, [j.at ? ago(j.at) : '还没跑过', state(j)]))),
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

export default host => definePlugin(backupPlugin({ menus: [{ path: '/backups', title: '备份', component: createPage(host) }] }))
