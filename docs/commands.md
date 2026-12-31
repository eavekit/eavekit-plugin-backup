# 备份的命令和配置

命令由服务器上的定时任务跑，用单独的数据库账号，不经过站点。恢复和演练时，临时文件夹要放得下没压缩的整份数据。

```bash
python -m eavekit_backup new-backup-key                     # 生成 backup_key
python -m eavekit_backup --ops ops.toml backup              # 每天
python -m eavekit_backup --ops ops.toml backup-check        # 每月
python -m eavekit_backup --ops ops.toml backups             # 有哪些备份，哪份是升级前留的
python -m eavekit_backup --ops ops.toml restore [哪一份]     # 恢复到 owner 指的那个空库，--to 换一个库名
python -m eavekit_backup --ops ops.toml backup --before 1   # 升级前做，1 是现在的版本号
python -m eavekit_backup --ops ops.toml check-backup --before 1   # 退回前先看那份全不全，再 restore --before 1
python -m eavekit_backup --offsite offsite.toml send-backups
python -m eavekit_backup --offsite offsite.toml fetch-backups 空文件夹
```

数据库是 MySQL、MariaDB 时：

- `backup` 的账号要有整个库的 `SELECT`、`SHOW VIEW`、`TRIGGER`，和演练那个库的全部权限。没有整个库的 `TRIGGER` 权限时，备份会报错并停止，因为导出命令看不到触发器，也不会提示。库里有触发器（装了安全防护就有）、又开着二进制日志的，演练和恢复还要打开 `log_bin_trust_function_creators`。
- 只往空库里恢复。它建表撤不回来，做到一半失败了，删掉那个库重新建一个再来。建库写 `CHARACTER SET utf8mb4 COLLATE utf8mb4_bin`。
- 一种数据库的备份不能恢复到另一种里，MySQL 和 MariaDB 之间也没有试过。

同时只会跑一个备份，后来的等前一个做完。演练和恢复的时候，备份也先等着。异地备份碰上本机在清理，会自己重来。

## 配置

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

## 现在备一次

要用“现在备一次”，给站点一个能写的文件夹，和 `status` 分开，`backup_ask` 填里面的一个文件，再加一条每分钟的定时任务。没人点就什么都不做：

```bash
python -m eavekit_backup --ops ops.toml backup --if-asked /ask/backup
```

它只看这个文件的时间，不读内容。离上次备成不到十分钟，先等着，到时间再跑；没备成的三分钟后再试。`ops.toml` 里的 `status` 一定要写。

## 服务器没了，从零恢复

备份里只有数据库。下面这些不在里面，平时就要放一份在服务器以外，能打开备份的钥匙不要和备份放在一起：

| 要有的 | 少了会怎样 |
|---|---|
| `ops.toml` 里的 `backup_key` | 备份打不开，没有别的办法 |
| `offsite.toml` | 去存储商那里还能重新拿钥匙，多花点时间 |
| 站点的主密钥 | 数据库恢复得出来，里面加密的内容读不出 |
| 站点的配置，和当时那一版的程序 | 要重新填，还可能对不上旧数据库 |
| 站点和插件存在硬盘上的文件，例如网盘里的 | 只剩数据库里的名字，文件没了 |

照这个顺序：

1. 在新服务器上装好同一版程序和数据库，建好账号和空库，把上面几样放回去，站点先不要启动。
2. `fetch-backups 空文件夹` 取回备份，再把 `ops.toml` 的 `folder` 指到它。
3. `backups` 看有哪几份，`restore` 恢复最新的，或者写明哪一份。目标库不是空的会拒绝。
4. 启动站点，登录，打开一条加密过的内容，能读出来才算数。
5. 重新装上定时任务，跑一次 `backup` 和 `backup-check`。

每年照着在另一台机器上走一遍。平时的演练只证明备份能恢复，不证明这几样都还找得到。
