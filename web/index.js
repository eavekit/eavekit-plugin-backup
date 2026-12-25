// 备份没有页面，只报个名字，站点的清单里前后端对得上
export const backupPlugin = ({ menus = [] } = {}) => ({ name: 'backup', protocol: '0.1', requires: [], menus })
