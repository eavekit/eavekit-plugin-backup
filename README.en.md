<img src="docs/banner.svg" width="100%" alt="Backup: it only counts once you've really restored from it">

# Backup

[简体中文](README.md) | English

[![Version](https://img.shields.io/github/v/release/eavekit/eavekit-plugin-backup?label=Version)](https://github.com/eavekit/eavekit-plugin-backup/releases/latest)
[![Tests](https://img.shields.io/github/actions/workflow/status/eavekit/eavekit-plugin-backup/check.yml?event=pull_request&label=Tests)](https://github.com/eavekit/eavekit-plugin-backup/actions/workflows/check.yml)
[![Framework](https://img.shields.io/badge/dynamic/regex?url=https%3A%2F%2Fraw.githubusercontent.com%2Feavekit%2Feavekit-plugin-backup%2Fmain%2Fpyproject.toml&search=eavekit%3E%3D%28%5B0-9.%5D%2B%29&replace=%E2%89%A5%20$1&label=Framework&color=blue)](https://github.com/eavekit/eavekit/releases)
[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2Feavekit%2Feavekit-plugin-backup%2Fmain%2Fpyproject.toml&label=Python)](https://www.python.org/downloads/)
[![License](https://img.shields.io/github/license/eavekit/eavekit-plugin-backup?label=License)](LICENSE)

Encrypted daily backups, regular restore tests and off-site copies.

## What it does

- Backups are encrypted and deduplicated. The last 7 days, 4 weeks and 6 months are kept, with only the last backup of each day.
- Restore tests: restores the latest backup to a temporary database and checks the row count of every table.
- Backups made before an upgrade are kept separately for rolling back, for the last three versions.
- Supports off-site backups to object storage. What's uploaded is already encrypted, and if many local backups suddenly disappear, the off-site ones aren't deleted to match.
- Shows the status of backups, restore tests and off-site backups in the admin panel, where you can click “Back up now”.
- Reports to the Alerts plugin when there's been no backup for a long time, a backup failed, there's never been an off-site backup or the disk is almost full.
- Available in Simplified Chinese and English.

Backups are made by a scheduled task on the server under its own account. The web site can't get at the backup key.

It doesn't back up files (only the database), and you can't restore from the page.

## Install and turn on

Requires protocol 0.1 and framework 0.1.32. Creating the plugin takes no arguments. It can back up PostgreSQL, MySQL and MariaDB, but not SQLite.

```bash
pip install vendor/*.whl
```

```python
kit = Kit(Site(), [Backup()])
```

These commands must be in `PATH`, and no older than the database:

| Database | Commands |
|---|---|
| PostgreSQL | `pg_dump`, `pg_restore`, `psql` |
| MySQL | `mysqldump`, `mysql` |
| MariaDB | `mariadb-dump`, `mariadb` |

MySQL and MariaDB also need `pip install 'eavekit-backup[mysql]'`.

1. Run `python -m eavekit_backup new-backup-key` to create the backup key. **If you lose the key, the backups can't be opened**, so keep another copy somewhere other than the server.
2. Write `ops.toml`. Run `backup` once a day and `backup-check` once a month.
3. For off-site backups, write `offsite.toml` and run `send-backups` once a day.
4. For “Back up now”, fill in `backup_ask` and add a scheduled task that runs every minute.

For how to write both files, all the commands, and how to recover from a broken server, see [docs/commands.md](docs/commands.md) (Chinese).

On a site with Plugin Manager, install it from the admin panel and it's ready to use. To add the page yourself:

```js
import backup from 'eavekit-backup-web/page.js'
```

Put `backup(host)` in the `plugins` of `createKit`.

“Last backup” can go on the home page, in the sidebar, in a dialog or in the top bar. Choose the place in your site.

To stop using it, remove the plugin from the list and restart. The backup commands aren't affected and still work.

## Dependencies

No other plugin is required.

- Required: the site provides `storage`. The backup commands pass their results to the site through this folder, and the site only needs read access.
- For other plugins: problems with backups, restore tests and off-site backups are reported in `monitor.checks`, which the Alerts plugin reads. Without Alerts everything still works, but no alerts are sent.
- Outside connections: off-site backups connect to the bucket in your configuration.
- Deployment scripts use the command `python -m eavekit_backup` and the `backup.json` in the site's folder. If your site has its own command line, add these commands to it with `eavekit_backup.__main__.add(subcommands)`.

## Settings

| Key | Name | Default | Description |
|---|---|---|---|
| `backup_ask` | Request file for “Back up now” | Empty | A file the site can write to. Leave empty to turn this off |
| `backup_away` | Remind me when there's no off-site backup | On | Turn this off if you keep off-site copies another way |

## Permissions

| Key | What it allows | Suggested for |
|---|---|---|
| `backup:read` | View backup status | Administrators |
| `backup:run` | Back up now | Administrators |

## API

| Route | Who can call it | What it does |
|---|---|---|
| `GET /admin/backups` | `backup:read` | Returns when backups, restore tests and off-site backups last ran, with results and details, plus the list of backups and the free disk space |
| `POST /admin/backups/now` | `backup:run` | Backs up now. Returns 409 if there was a backup in the last ten minutes or one is already waiting |

## Tables

None. Backup files contain the whole database, including personal data, and all of it is encrypted.

For tables whose comment (`COMMENT`) is `不进备份` (“not backed up”) and PostgreSQL tables that aren't logged (`UNLOGGED`), only the structure is backed up, not the contents. They're empty after a restore. If a plugin has data that should disappear when it expires, keep it in a table with the comment `不进备份`, written exactly like that in Chinese. `UNLOGGED` tables are emptied after the database crashes, so use them only for temporary data that you can afford to lose.

The results of backups and restore tests list the tables that had only their structure backed up, for example “2 tables are backed up without contents: a, b”. You can see this in the command output and on the “Backup” page in the admin panel. Make sure none of them holds anything you need to keep.

- Other tables shouldn't have foreign keys that point to these tables. On PostgreSQL, restoring fails if such a key has a value, and so does the restore test. MySQL and MariaDB can restore, but the row that the key points to doesn't exist.
- For PostgreSQL partitioned tables, put the comment on the main table and on every partition. With only the main table marked, the partitions' contents still go into the backup. With only the partitions marked, the restore test fails because the row counts differ.

## Disable and remove

After you disable the plugin, the backup files and scheduled tasks stay and backups go on as usual, just without reminders. If you no longer need backups, turn off the scheduled tasks first, then delete the backup folder.

## Upgrade notes

For what changed in each version, how to upgrade and whether you can roll back, see [CHANGELOG.md](CHANGELOG.md) (Chinese).

## Development

```bash
pip install vendor/*.whl
pip install --find-links vendor -e '.[dev]'
pytest && (cd web && node --test)
```

[Testing](https://github.com/eavekit/eavekit/blob/main/docs/en/test-a-plugin.md) · [Releasing](https://github.com/eavekit/eavekit/blob/main/docs/release.md) (Chinese)

## License

[Apache-2.0](LICENSE)
