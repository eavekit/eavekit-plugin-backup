# 备份 backup

## 做什么

加密备份、恢复、恢复演练、异地备份，都是命令，由服务器上的定时任务跑，用单独的数据库账号，不经过站点。站点里的部分只负责发现它们没跑好。

- 备份用 SunLatch 的快照库：加密、去重，留最近 7 天、4 周、6 个月，每天只留最后一份。
- `backup-check` 把最新的一份恢复到临时库，核对每张表的条数。没有恢复过的备份不算数。
- `backup --before 版本` 做的那份单独留住，不跟着每天的清理删，留最近三个版本，给退回旧版用。
- 异地备份走 S3 接口，传出去的本来就是加密的，那个程序拿不到备份密钥和数据库密码。本机备份突然少了一大半时不会跟着删，会报错。
- 备份、异地备份 26 小时没跑，演练 33 天没跑，或者硬盘剩不到一成，会交给告警插件。

不做的：备份文件（只备份数据库）、在页面上点一下就备份或恢复。

## 安装和开关

需要协议 0.1。命令只能备份 PostgreSQL，要有版本不低于数据库的 `pg_dump`、`pg_restore` 和 `psql`。恢复和演练时，临时文件夹要放得下没压缩的整份数据。

```python
kit = Kit(Site(), [Backup()])
```

不要它：从清单里去掉，重启。命令和这个开关无关，一直能用。

```bash
python -m eavekit_backup new-backup-key                     # 生成 backup_key
python -m eavekit_backup --ops ops.toml backup              # 每天
python -m eavekit_backup --ops ops.toml backup-check        # 每月
python -m eavekit_backup --ops ops.toml restore [哪一份]     # 恢复到 owner 指的那个空库，--to 换一个库名
python -m eavekit_backup --ops ops.toml backup --before 1   # 升级前做，1 是现在的版本号
python -m eavekit_backup --ops ops.toml check-backup --before 1   # 退回前先看那份全不全，再 restore --before 1
python -m eavekit_backup --offsite offsite.toml send-backups
python -m eavekit_backup --offsite offsite.toml fetch-backups 空文件夹
```

站点有自己的命令行时，用 `eavekit_backup.__main__.add(子命令)` 加进去。

`ops.toml`，只有备份程序能读：

| 键 | 默认 | 说明 |
|---|---|---|
| `backup` | 必填 | 只读账号的数据库地址，另外要能建临时库 |
| `backup_key` | 必填 | **丢了就打不开备份**，要另外抄一份放在服务器以外 |
| `owner` | 空 | 能建表的账号，只有恢复时用 |
| `folder` | `backups` | 备份放哪 |
| `status` | 空 | 跑完在这里记一笔，写站点给这个插件的目录 |
| `drill` | `backup_drill` | 演练用的临时库，**会先删掉同名的** |
| `hours` | 8 | 按哪个时区算一天，比 UTC 早几小时 |

`offsite.toml`：`address` 存储桶的地址、`region`、`key_id`、`key_secret`、`prefix`（默认 `backup`）、`folder`、`status`。给一个只能读写这个桶的子账号。

别的程序也用这两份文件时，把自己的写在 `[other]` 里，多写或写错的键会报错。

## 依赖

要站点提供 `storage`：命令和站点靠这个目录交接结果，站点只读就够。

往公共位置 `monitor.checks` 放了哪里没跑好，由告警插件来问。没装告警也能跑，只是没人说。

别的包：SunLatch 1.x。异地备份会连你填的存储桶。

## 设置

没有。

## 权限

没有。

## 接口

没有。

## 数据表

没有。备份文件里有整个数据库，包括个人信息，都是加密的。

## 停用和移除

去掉插件后，备份文件和定时任务都还在，照常备份，只是没人提醒。不再要备份了，先停掉定时任务，再删备份文件夹。

## 升级记录

### 0.1.0

第一版，没有升级步骤。从晴窗搬来，以前的备份能直接接着用。异地备份的 `prefix` 原来默认是 `sunpane`，没写过这一项的，先写上 `prefix = "sunpane"`，不然会整份重传到新的位置。
