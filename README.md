<img src="docs/banner.svg" width="100%" alt="备份：真的恢复过一遍，才算数">

# 备份

简体中文 | [English](README.en.md)

[![版本](https://img.shields.io/badge/%E7%89%88%E6%9C%AC-0.2.13-blue)](https://github.com/eavekit/eavekit-plugin-backup/releases/latest)
[![测试](https://github.com/eavekit/eavekit-plugin-backup/actions/workflows/check.yml/badge.svg?event=pull_request)](https://github.com/eavekit/eavekit-plugin-backup/actions/workflows/check.yml)
[![框架](https://img.shields.io/badge/%E6%A1%86%E6%9E%B6-%E2%89%A5%200.1.32-blue)](https://github.com/eavekit/eavekit/releases)
[![Python](https://img.shields.io/badge/Python-%E2%89%A5%203.12-blue)](https://www.python.org/downloads/)

每日加密备份，定期恢复演练，支持异地备份。

## 做什么

- 备份加密并去重，保留最近 7 天、4 周和 6 个月，每天只保留最后一份。
- 恢复演练：将最新的备份恢复到临时数据库，核对每张表的行数。
- 升级前的备份单独保留，用于回退版本，保留最近三个版本。
- 支持异地备份到对象存储。上传的内容已加密，本机备份突然大量减少时不会同步删除。
- 在后台查看备份、演练和异地备份的状态，可以点击“立即备份”。
- 长时间没有备份、备份失败、一直没有异地备份或硬盘将满时，交给告警插件。
- 界面支持简体中文和英文。

备份由服务器上的定时任务使用单独的账号执行，网页无法接触备份密钥。

不支持：备份文件（只备份数据库）、在页面上恢复。

## 安装和开关

需要协议 0.1、框架 0.1.32，创建插件时无需参数。支持备份 PostgreSQL、MySQL 和 MariaDB，不支持 SQLite。

```bash
pip install vendor/*.whl
```

```python
kit = Kit(Site(), [Backup()])
```

以下命令需要在 `PATH` 中，版本不低于数据库：

| 数据库 | 命令 |
|---|---|
| PostgreSQL | `pg_dump`、`pg_restore`、`psql` |
| MySQL | `mysqldump`、`mysql` |
| MariaDB | `mariadb-dump`、`mariadb` |

MySQL 和 MariaDB 还需要运行 `pip install 'eavekit-backup[mysql]'`。

1. 运行 `python -m eavekit_backup new-backup-key` 生成备份密钥。**密钥丢失后无法打开备份**，需要另外在服务器以外保存一份。
2. 编写 `ops.toml`，每天运行一次 `backup`，每月运行一次 `backup-check`。
3. 需要异地备份时，编写 `offsite.toml`，每天运行一次 `send-backups`。
4. 需要“立即备份”时，填写 `backup_ask`，并添加一条每分钟运行的定时任务。

两份配置的写法、全部命令和服务器损坏后的恢复步骤，见 [docs/commands.md](docs/commands.md)。

安装了插件管理的站点，在后台安装后即可使用。自行接入页面时：

```js
import backup from 'eavekit-backup-web/page.js'
```

将 `backup(host)` 放进 `createKit` 的 `plugins`。

“上次备份”可放在首页、侧边栏、弹窗和顶栏，位置在站点中调整。

停用：从清单中移除插件，然后重启。备份命令不受影响，仍可使用。

## 依赖

没有必须安装的插件。

- 必需：站点提供 `storage`。备份命令通过该目录向站点提供结果，站点只需要读取权限。
- 提供给其他插件：备份、演练和异地备份出现问题时，在 `monitor.checks` 中报告，由告警插件读取。没有安装告警插件时不影响使用，只是不发送告警。
- 外部连接：异地备份连接设置中填写的存储桶。
- 部署脚本使用命令 `python -m eavekit_backup` 和站点目录中的 `backup.json`。站点有自己的命令行时，使用 `eavekit_backup.__main__.add(子命令)` 加入。

## 设置

| 键 | 名称 | 默认 | 说明 |
|---|---|---|---|
| `backup_ask` | “立即备份”的请求文件 | 空 | 站点有写入权限的文件；留空则不启用 |
| `backup_away` | 未配置异地备份时提醒 | 开 | 已使用其他方式异地保存的，可以关闭 |

## 权限

| 键 | 能做什么 | 建议给谁 |
|---|---|---|
| `backup:read` | 查看备份状态 | 管理员 |
| `backup:run` | 立即备份 | 管理员 |

## 接口

| 接口 | 谁能调 | 做什么 |
|---|---|---|
| `GET /admin/backups` | `backup:read` | 返回备份、演练和异地备份最近一次的运行时间、结果和说明，以及备份列表和硬盘剩余空间 |
| `POST /admin/backups/now` | `backup:run` | 立即备份，十分钟内已备份过或正在等待时返回 409 |

## 数据表

没有。备份文件包含整个数据库，包括个人信息，全部加密。

说明（`COMMENT`）为 `不进备份` 的表和 PostgreSQL 中不记录日志的表（`UNLOGGED`）只备份结构，不包含内容，恢复后为空表。插件中到期后应当消失的数据，应存放在说明为 `不进备份` 的表中。`UNLOGGED` 的表在数据库异常终止后会清空，只适合存放丢失也没有影响的临时数据。

备份和演练的结果会列出只备份结构的表，例如“另有 2 张表只备份结构：a、b”，在命令输出和后台的“备份”页中都能看到。请确认其中没有需要保留的表。

- 其他表不要用外键指向这些表。PostgreSQL 中，外键有值时恢复会失败，演练也会报错；MySQL 和 MariaDB 能够恢复，但外键指向的行不存在。
- PostgreSQL 的分区表，主表和每个分区都要写说明。只写主表时，分区的内容仍会进入备份；只写分区时，演练会因行数不一致而报错。

## 停用和移除

停用后，备份文件和定时任务保留，照常备份，只是不再提醒。不再需要备份时，先停用定时任务，再删除备份文件夹。

## 升级记录

### 0.2.13

各版本的更新内容、升级方法和能否回退，见 [CHANGELOG.md](CHANGELOG.md)。

## 开发

```bash
pip install vendor/*.whl
pip install --find-links vendor -e '.[dev]'
pytest && (cd web && node --test)
```

[测试方法](https://github.com/eavekit/eavekit/blob/main/docs/test-a-plugin.md) · [发版方法](https://github.com/eavekit/eavekit/blob/main/docs/release.md)

## 许可证

[Apache-2.0](LICENSE)
