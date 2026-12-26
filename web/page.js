// 现成的备份页，在后台安装时由插件管理加载。站点也可以不用它，照 index.js 自己写
import { h } from 'vue'
import { backupPlugin, createBackup } from './index.js'
import { ago, inZone, page, size, stamp } from './parts.js'

// 从来没往别处传过
const alone = j => j.job === 'send-backups' && !j.at

export const createPage = host => {
  inZone(host)
  const backup = createBackup(host)
  const load = async ({ s }) => { s.got = await backup.load() }
  const now = k => async () => { await backup.now(); await load(k); k.say('已提交备份，稍后开始') }
  const state = j => alone(j) ? h('small', { class: 'bad' }, '未配置异地备份，服务器损坏时会与数据一同丢失') : j.ok === false ? h('small', { class: 'bad' }, `失败：${j.text}`) : j.late ? h('small', { class: 'bad' }, '长时间未执行，请检查服务器上的定时任务') : j.text
  return page('backup', '备份', {
    state: { got: null }, load, fresh: true,
    view: k => {
      const { jobs, items, disk, asked, can_ask: can } = k.s.got
      return [
        h('ul', jobs.map(j => k.row(j.job, j.name, [j.at ? ago(j.at) : !alone(j) && '尚未执行', state(j)]))),
        h('p', `磁盘剩余 ${size(disk.free)}，共 ${size(disk.total)}`),
        can && host.can('backup:run') && h('div', { class: 'acts' }, asked ? h('span', { class: 'none' }, '等待备份') : k.main('立即备份', now(k))),
        h('h3', '备份列表'),
        items.length ? h('ul', items.map(x => k.row(x.name, stamp(x.at), [
          [size(x.size), x.before && '升级前备份', x.checked && '已通过恢复演练', x.sent === true && '已同步到异地', x.sent === false && '未同步到异地'].filter(Boolean).join('，'),
          x.bad && h('small', { class: 'bad' }, '备份无法读取')
        ]))) : k.none('暂无备份')
      ]
    }
  })
}

/** 上次备份怎样，放在首页、侧边栏这些地方。放在顶栏是一个按钮，不能备或正在等的时候不出现 */
export const createLast = host => {
  const backup = createBackup(host)
  const load = async ({ s }) => { s.got = await backup.load() }
  const now = k => async () => { await backup.now(); await load(k); if (host.say) host.say('已提交备份，稍后开始'); else if (!k.strip) k.say('已提交备份，稍后开始') }
  return page('backup', '上次备份', {
    small: true, state: { got: null }, load, fresh: true, again: () => host.changed?.('/admin/backups'),
    view: k => {
      const { items, jobs, disk, asked, can_ask: can } = k.s.got, may = can && host.can('backup:run') && !asked
      if (k.strip) return may && k.act('立即备份', now(k))
      const bad = jobs.find(j => j.ok === false || j.late), good = items.find(x => !x.bad)
      return [
        h('p', [good ? `${ago(good.at)}，${size(good.size)}` : '暂无备份', h('small', `磁盘剩余 ${size(disk.free)}`)]),
        bad && h('p', { class: 'bad' }, bad.ok === false ? `${bad.name}失败：${bad.text}` : `${bad.name}长时间未执行`),
        h('div', { class: 'acts' }, [may ? k.act('立即备份', now(k)) : asked && h('span', { class: 'none' }, '等待备份'), host.go && k.button('查看全部', () => { k.shut(); host.go('/backups') })])
      ]
    }
  })
}

export default host => backupPlugin({
  blocks: [
    { id: 'all', path: '/backups', title: '备份', component: createPage(host), fits: ['page', 'settings'], perm: 'backup:read' },
    { id: 'last', title: '上次备份', component: createLast(host), fits: ['home', 'side', 'dialog', 'top'], at: ['home'], perm: 'backup:read', order: 70 }
  ]
})
