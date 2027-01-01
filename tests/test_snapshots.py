"""真的备份再恢复。要 PostgreSQL 和 pg_dump，EAVEKIT_TEST_DB 指到空库才跑。"""

import fcntl
import json
import os
import shutil
import sys
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag
from eavekit.sql import MARK, wipe
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sunlatch.snapshots import b64

from eavekit_backup import __main__ as commands
from eavekit_backup import snapshots as b
from eavekit_backup.config import Ops
from eavekit_backup.notes import Notes

PG = os.environ.get("EAVEKIT_TEST_DB")
MYSQL = PG and b.is_mysql(b.driver(PG))
TOOL = "pg_dump" if not MYSQL else "mysqldump" if shutil.which("mysqldump") else "mariadb-dump"
pytestmark = pytest.mark.skipif(not PG or not shutil.which(TOOL), reason="要有数据库和它的导出命令")

NEW = "CREATE DATABASE backup_restored" + (" CHARACTER SET utf8mb4 COLLATE utf8mb4_bin" if MYSQL else "")


@pytest.fixture
def db():
    engine = create_engine(PG, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        wipe(engine)
        odd = engine.dialect.identifier_preparer.quote("Odd name")
        for line in ("CREATE TABLE notes (text varchar(200))", "INSERT INTO notes VALUES ('备份我')", f"CREATE TABLE {odd} (a int)"):
            conn.execute(text(line))
        yield conn
    engine.dispose()


@pytest.fixture
def ops(db, tmp_path):
    return Ops(backup=PG, backup_key=b64(os.urandom(32)), folder=str(tmp_path / "backups"))


def test_backup_drill_and_restore(ops, db):
    name = b.create(ops, datetime(2026, 12, 25, 4, 20))["name"]
    assert Path(ops.folder).stat().st_mode & 0o777 == 0o700
    assert not any("备份我".encode() in f.read_bytes() for f in Path(ops.folder).rglob("*") if f.is_file())
    db.execute(text("INSERT INTO notes VALUES ('备份以后来的')"))
    got = b.drill(ops)
    assert got["name"] == name == "20261225-042000" and got["table_counts"] == {MARK: 0, "Odd name": 0, "notes": 1}
    db.execute(text("DROP DATABASE IF EXISTS backup_restored"))
    db.execute(text(NEW))
    url = b.driver(PG).set(database="backup_restored")
    try:
        with pytest.raises(InvalidTag):
            b.restore(replace(ops, backup_key=b64(os.urandom(32))), name, url.render_as_string(hide_password=False))
        b.restore(ops, name, url.render_as_string(hide_password=False))
        engine = create_engine(url)
        with engine.connect() as conn:
            assert conn.scalars(text("SELECT text FROM notes")).all() == ["备份我"]
        engine.dispose()
    finally:
        db.execute(text("DROP DATABASE backup_restored" + ("" if MYSQL else " WITH (FORCE)")))


@pytest.mark.parametrize("name", ["marks", 'Odd.* "marks"'])
@pytest.mark.parametrize("how", ["COMMENT"] if MYSQL else ["COMMENT", "UNLOGGED"])
def test_temporary_tables_come_back_empty(ops, db, how, name):
    marks = db.dialect.identifier_preparer.quote(name)
    db.execute(text(f"CREATE {'UNLOGGED' if how == 'UNLOGGED' else ''} TABLE {marks} (tag text)" + (" COMMENT '不进备份'" if MYSQL else "")))
    if how == "COMMENT" and not MYSQL:
        db.execute(text(f"COMMENT ON TABLE {marks} IS '不进备份'"))
    db.execute(text(f"INSERT INTO {marks} VALUES ('过期就该没了')"))
    done, tried = b.create(ops), b.drill(ops)
    taken, told = done["name"], tried["table_counts"]
    assert name not in told and told["notes"] == 1 and done["empty"] == tried["empty"] == [name]
    db.execute(text("DROP DATABASE IF EXISTS backup_restored"))
    db.execute(text(NEW))
    url = b.driver(PG).set(database="backup_restored")
    try:
        b.restore(ops, taken, url.render_as_string(hide_password=False))
        engine = create_engine(url)
        with engine.connect() as conn:
            assert conn.scalar(text(f"SELECT count(*) FROM {marks}")) == 0
        engine.dispose()
    finally:
        db.execute(text("DROP DATABASE backup_restored" + ("" if MYSQL else " WITH (FORCE)")))


@pytest.mark.skipif(bool(MYSQL), reason="以前的备份只有 PostgreSQL 的")
def test_old_backups_counted_temporary_tables_too(ops, db, monkeypatch):
    """只升级了一半：备份是旧版做的，演练是新版做的。"""
    db.execute(text("CREATE TABLE marks (tag text) COMMENT '不进备份'" if MYSQL else "CREATE UNLOGGED TABLE marks (tag text)"))
    db.execute(text("INSERT INTO marks VALUES ('临时的')"))
    with monkeypatch.context() as old:
        old.setattr(b, "_short", lambda conn: set())
        b.create(ops)
    assert b.drill(ops)["table_counts"]["marks"] == 1


def test_says_which_tables_are_left_empty(ops, db, monkeypatch, tmp_path, capsys):
    """误写了说明的表不能悄悄不进备份：命令和页面都说得出是哪几张。"""
    (tmp_path / "status").mkdir()
    (tmp_path / "ops.toml").write_text(f'backup = "{PG}"\nbackup_key = "{ops.backup_key}"\nfolder = "{ops.folder}"\nstatus = "{tmp_path / "status"}"\n', "utf-8")
    page = lambda: {x["job"]: x["text"] for x in Notes(tmp_path / "status").last()}

    def run(job):
        monkeypatch.setattr(sys, "argv", ["eavekit-backup", "--ops", str(tmp_path / "ops.toml"), job])
        commands.main()
        return capsys.readouterr().out.strip()

    for job in ("backup", "backup-check"):
        assert "只备份结构" not in run(job)
    for name in ("marks", "codes"):
        db.execute(text(f"CREATE TABLE {name} (tag text)" + (" COMMENT '不进备份'" if MYSQL else "")))
        if not MYSQL:
            db.execute(text(f"COMMENT ON TABLE {name} IS '不进备份'"))
    time.sleep(1.1)  # 名字精确到秒
    for job in ("backup", "backup-check"):
        said = run(job)
        assert said.endswith("。另有 2 张表只备份结构：codes、marks") and page()[job] == said


def test_drill_notices_a_bad_backup(ops):
    b.create(ops)
    file = next(Path(ops.folder).glob("objects/*/*"))
    data = bytearray(file.read_bytes())
    data[len(data) // 2] ^= 1
    file.write_bytes(data)
    with pytest.raises(RuntimeError, match="已损坏"):
        b.drill(ops)


def test_drill_never_touches_the_live_database(ops):
    b.create(ops)
    with pytest.raises(RuntimeError, match="正在用的库"):
        b.drill(replace(ops, drill=b.driver(PG).database))


@pytest.mark.skipif(not MYSQL, reason="只管 MySQL 和 MariaDB")
def test_mysql_keeps_everything_as_it_was(ops, db):
    """换行、引号、字节、像 SQL 的文字都原样回来；触发器换了账号也在；不往有东西的库里放。"""
    odd = "一行\n二行\r\n'\"\\ `x`\nINSERT INTO `notes` VALUES ('假的');\n-- Dump completed\n😀"
    db.execute(text("CREATE TABLE more (id int PRIMARY KEY, words longtext, raw longblob, at datetime(6))"))
    db.execute(text("INSERT INTO more VALUES (1, :w, :r, '2026-12-26 01:02:03.456789'), (2, NULL, NULL, NULL)"), {"w": odd, "r": bytes(range(256))})
    db.execute(text("CREATE TRIGGER keep BEFORE DELETE ON more FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'no'"))
    name = b.create(ops)["name"]
    assert b.drill(ops)["table_counts"] == {MARK: 0, "Odd name": 0, "more": 2, "notes": 1}
    for line in ("DROP DATABASE IF EXISTS backup_restored", NEW, "DROP USER IF EXISTS backup_mover", "CREATE USER backup_mover IDENTIFIED BY 'a\"b\\\\c#'",
                 "GRANT ALL ON backup_restored.* TO backup_mover"):
        db.execute(text(line))
    if not db.dialect.is_mariadb:
        db.execute(text("SET GLOBAL log_bin_trust_function_creators = 1"))
    url = b.driver(PG).set(database="backup_restored", username="backup_mover", password='a"b\\c#').render_as_string(hide_password=False)
    engine = create_engine(b.driver(url))
    try:
        b.restore(ops, name, url)
        with engine.connect() as conn:
            assert conn.execute(text("SELECT words, raw, at FROM more WHERE id = 1")).one() == (odd, bytes(range(256)), datetime(2026, 12, 26, 1, 2, 3, 456789))
            with pytest.raises(DBAPIError, match="no"):
                conn.execute(text("DELETE FROM more"))
        with pytest.raises(RuntimeError, match="空库"):
            b.restore(ops, name, url)
        with pytest.raises(RuntimeError, match="另一种数据库"):
            b.restore(ops, name, "postgresql://nobody@127.0.0.1/x")
    finally:
        engine.dispose()
        db.execute(text("DROP DATABASE backup_restored"))
        db.execute(text("DROP USER backup_mover"))


@pytest.mark.skipif(not MYSQL, reason="只管 MySQL 和 MariaDB")
@pytest.mark.parametrize("how", ["direct", "role"])
def test_mysql_backup_stops_without_the_trigger_right(ops, db, how):
    """账号少这个权限时，导出命令会悄悄漏掉触发器。补上以后备份里要有。"""
    base = b.driver(PG).database
    db.execute(text("CREATE TRIGGER keep BEFORE DELETE ON notes FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'no'"))
    for line in ("DROP USER IF EXISTS backup_reader", "DROP ROLE IF EXISTS backup_role", "CREATE USER backup_reader IDENTIFIED BY 'reader'", "CREATE ROLE backup_role",
                 f"GRANT SELECT, SHOW VIEW ON `{base}`.* TO backup_reader"):
        db.execute(text(line))
    reader = replace(ops, backup=b.driver(PG).set(username="backup_reader", password="reader").render_as_string(hide_password=False))
    try:
        with pytest.raises(RuntimeError, match="TRIGGER"):
            b.create(reader)
        assert b.library(ops).snapshots() == []
        if how == "direct":
            db.execute(text(f"GRANT TRIGGER ON `{base}`.* TO backup_reader"))
        else:
            db.execute(text(f"GRANT TRIGGER ON `{base}`.* TO backup_role"))
            db.execute(text("GRANT backup_role TO backup_reader"))
            db.execute(text(f"SET DEFAULT ROLE backup_role {'FOR' if db.dialect.is_mariadb else 'TO'} backup_reader"))
        name = b.create(reader)["name"]
        b.library(ops).restore(name, Path(ops.folder).parent / "out")
        assert b"TRIGGER" in (Path(ops.folder).parent / "out/dump").read_bytes()
    finally:
        db.execute(text("DROP USER backup_reader"))
        db.execute(text("DROP ROLE backup_role"))


def test_old_backups_go(ops):
    for day in range(1, 11):
        b.create(ops, datetime(2026, 12, day, 4, 20))
    b.library(ops).prune(b.KEEP)
    assert b.library(ops).snapshots()[-7:] == [f"202612{d:02}-042000" for d in range(4, 11)]
    assert b.drill(ops)["name"] == "20261210-042000"


def test_backup_before_an_upgrade_stays(ops):
    """升级前那份不跟着每天的清理删，退回时按版本号找得到。"""
    for hour, version in enumerate(["1", "2", "3", "4"]):
        b.keep_before(ops, version, b.create(ops, datetime(2026, 12, 1, hour))["name"])
    for day in range(1, 30):
        b.create(ops, datetime(2027, 1, day, 4, 20))
    b.library(ops).prune(b.KEEP)
    names = b.library(ops).snapshots()
    assert [n for n in names if n.startswith("202612")] == ["20261201-010000", "20261201-020000", "20261201-030000"]  # 只留最近三个
    assert b.pick(ops, version="2") == "20261201-010000" and b.pick(ops) == names[-1]
    b.intact(ops, "20261201-010000")
    for wrong in ({"version": "1"}, {"name": "20200101-000000"}):
        with pytest.raises(RuntimeError, match="没有"):
            b.pick(ops, **wrong)


def test_list_says_which_are_kept_and_which_are_broken(ops):
    assert b.listed(ops) == []
    b.keep_before(ops, "1", b.create(ops, datetime(2026, 12, 1))["name"])
    b.create(ops, datetime(2026, 12, 2))
    (Path(ops.folder) / "snapshots/20261202-000000.snap").write_bytes(b"x")
    old, bad = b.listed(ops)
    assert old["name"] == "20261201-000000" and old["size"] > 0 and old["before"] == "1" and old["at"] and "无法读取" in bad["bad"]


def test_commands(ops, monkeypatch, capsys, tmp_path):
    (tmp_path / "status").mkdir()
    file = tmp_path / "ops.toml"
    file.write_text(f'backup = "{PG}"\nbackup_key = "{ops.backup_key}"\nfolder = "{ops.folder}"\nstatus = "{tmp_path}/status"\n', "utf-8")
    for job, *more in (["backup", "--before", "1"], ["backup-check"], ["check-backup", "--before", "1"], ["backups"]):
        monkeypatch.setattr(sys, "argv", ["eavekit-backup", "--ops", str(file), job, *more])
        commands.main()
        if job in ("check-backup", "backups"):
            continue
        assert json.loads((tmp_path / f"status/{job}.json").read_text("utf-8"))["ok"]
    said = capsys.readouterr().out
    notes = Notes(tmp_path / "status", lambda: str(tmp_path / "asked"))
    (one,) = notes.items()
    assert one["before"] == "1" and one["checked"] and one["sent"] is None and one["size"] > 0 and str(ops.backup_key) not in (tmp_path / "status/list.json").read_text("utf-8")
    monkeypatch.setattr(sys, "argv", ["eavekit-backup", "--ops", str(file), "backup", "--if-asked", str(tmp_path / "asked")])
    commands.main()  # 没人点
    assert capsys.readouterr().out == ""
    (tmp_path / "asked").touch()
    commands.main()  # 刚备过，先等着
    assert capsys.readouterr().out == ""
    last = json.loads((tmp_path / "status/backup.json").read_text("utf-8"))
    (tmp_path / "status/backup.json").write_text(json.dumps({**last, "at": last["at"] - 700, "start": last["start"] - 700}), "utf-8")
    time.sleep(1.1)  # 名字精确到秒
    with b.locked(ops, fcntl.LOCK_SH):
        commands.main()  # 正在演练，不排队
    assert capsys.readouterr().out == ""
    commands.main()
    assert "KB" in capsys.readouterr().out and [x["before"] for x in notes.items()] == ["", "1"]  # 升级前那份还在
    assert "3 张表条数一致" in said and "完好" in said and "从版本 1 升级之前留的" in said


def test_nothing_is_cleaned_while_reading(ops):
    """演练和恢复彼此不用等，备份和清理要等它们。"""
    with b.locked(ops, fcntl.LOCK_SH), b.locked(ops, fcntl.LOCK_SH), pytest.raises(BlockingIOError), b.locked(ops, fcntl.LOCK_EX | fcntl.LOCK_NB):
        pass
    with b.locked(ops, fcntl.LOCK_EX | fcntl.LOCK_NB):
        pass


def test_asking_needs_somewhere_to_note(ops, monkeypatch, tmp_path):
    """没写 status 就不知道备过没有，会每分钟备一次，所以不让跑。"""
    (tmp_path / "ops.toml").write_text(f'backup = "{PG}"\nbackup_key = "{ops.backup_key}"\nfolder = "{ops.folder}"\n', "utf-8")
    monkeypatch.setattr(sys, "argv", ["eavekit-backup", "--ops", str(tmp_path / "ops.toml"), "backup", "--if-asked", str(tmp_path / "asked")])
    with pytest.raises(SystemExit, match="status"):
        commands.main()


def test_restore_with_newer_tools(tmp_path):
    """新版工具写的那句设置，旧数据库不认识；数据里长得一样的一行要留着。"""
    source, target, line = tmp_path / "a", tmp_path / "b", b"SET transaction_timeout = 0;\n"
    source.write_bytes(b"SET lock_timeout = 0;\n" + line + b"COPY t FROM stdin;\n" + line)
    b._drop_new_settings(source, target)
    assert target.read_bytes() == b"SET lock_timeout = 0;\nCOPY t FROM stdin;\n" + line
    source.write_bytes(b"COPY t FROM stdin;\n" + line)
    b._drop_new_settings(source, target)
    assert target.read_bytes() == source.read_bytes()
