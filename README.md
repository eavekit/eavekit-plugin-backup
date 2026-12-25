<img src="docs/banner.svg" width="100%" alt="备份：真的恢复过一遍，才算数">

# 备份

每天替你备一份，还会真的恢复一遍看看。没有恢复过的备份，不算数。

## 做什么

- 加密、去重，留最近 7 天、4 周、6 个月，每天只留最后一份。
- 恢复演练：把最新的一份恢复到临时库，核对每张表的条数。
- 升级前的那份单独留住，退回旧版用，留最近三个版本。
- 能再传一份到对象存储。传出去的本来就是加密的，本机备份突然少了一大半时不会跟着删。
- 后台能看有哪些备份、演练过没有、传走了没有，能点“现在备一次”。
- 太久没备、没备成、硬盘快满，会交给告警插件。

备份由服务器上的定时任务用自己的账号跑，网页碰不到备份密钥。

不做的：备份文件（只备份数据库）、在页面上恢复。

## 安装和开关

```bash
pip install vendor/*.whl
```

```python
kit = Kit(Site(), [Backup()])
```

1. `python -m eavekit_backup new-backup-key` 生成备份密钥。**丢了就打不开备份**，另外抄一份放在服务器以外。
2. 写好 `ops.toml`，每天跑一次 `backup`，每月跑一次 `backup-check`。
3. 要传到别处，再写 `offsite.toml`，每天跑一次 `send-backups`。
4. 要用“现在备一次”，填 `backup_ask`，加一条每分钟的定时任务。

两份配置怎么写、所有命令、怎么恢复，都在 [docs/commands.md](docs/commands.md)。

要协议 0.1，不用参数。只能备份 PostgreSQL，要有版本不低于数据库的 `pg_dump`、`pg_restore` 和 `psql`。

不要它：从清单里去掉，重启。命令和这个开关无关，一直能用。

## 依赖

- 必须有的：站点提供 `storage`。命令和站点靠这个目录交接结果，站点只读就够。
- 给别人用的：往公共位置 `monitor.checks` 放了哪里没跑好，由告警插件来问。没装告警也能跑，只是没人说。
- 异地备份会连你填的存储桶。
- 部署脚本会用到命令 `python -m eavekit_backup`，和站点目录里的 `backup.json`。站点有自己的命令行时，用 `eavekit_backup.__main__.add(子命令)` 加进去。

## 设置

| 键 | 名字 | 默认 | 说明 |
|---|---|---|---|
| `backup_ask` | “现在备一次”写在哪 | 空 | 站点能写的一个文件，空着就不开 |

## 权限

| 键 | 能做什么 | 建议给谁 |
|---|---|---|
| `backup:read` | 看备份跑得怎样 | 管理员 |
| `backup:run` | 现在备一次 | 管理员 |

## 接口

| 接口 | 谁能调 | 做什么 |
|---|---|---|
| `GET /admin/backups` | `backup:read` | 备份、演练、异地备份最近一次什么时候跑的、成没成、说了什么，有哪些备份，硬盘还剩多少 |
| `POST /admin/backups/now` | `backup:run` | 现在备一次，十分钟内备过或者正等着就回 409 |

## 数据表

没有。备份文件里有整个数据库，包括个人信息，都是加密的。

## 停用和移除

去掉插件后，备份文件和定时任务都还在，照常备份，只是没人提醒。不再要备份了，先停掉定时任务，再删备份文件夹。

## 升级记录

### 0.2.0

能在后台看有哪些备份，能点“现在备一次”。多了命令 `backups`、设置 `backup_ask`、权限 `backup:read` 和 `backup:run`。备份名单要等升级后第一次备份才有。异地备份和取回改成四个一起传，数据块全到了才传清单。没有升级步骤，备份文件的格式没变，能直接退回 0.1.0。

### 0.1.0

第一版，没有升级步骤。以前的备份能直接接着用。异地备份的 `prefix` 原来默认是 `sunpane`，没写过这一项的，先写上 `prefix = "sunpane"`，不然会整份重传到新的位置。

## 动手改

```bash
pip install vendor/*.whl
pip install --find-links vendor -e '.[dev]'
pytest && (cd web && node --test)
```

[怎么测](https://github.com/eavekit/eavekit/blob/main/docs/test-a-plugin.md) · [怎么发版](https://github.com/eavekit/eavekit/blob/main/docs/release.md)
