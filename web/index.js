// 备份的前端：只有逻辑，页面由站点写。恢复是服务器上的命令，这里能看，能叫它现在备一次
import { definePlugin } from 'eavekit-web'

export const backupPlugin = ({ blocks = [] } = {}) => definePlugin({ name: 'backup', protocol: '0.1', blocks })

// host.api 见协议第 10 节。jobs 每一条是 { job, name, at, ok, text, late }，at 是毫秒，没跑过是空的；disk 是 { free, total } 字节
// items 是有哪些备份，新的在前：{ name, at, size, before, bad, checked, sent }；asked 是点了还没跑，can_ask 是开没开
export const createBackup = ({ api }) => ({ load: () => api.get('/admin/backups'), now: () => api.post('/admin/backups/now') })
