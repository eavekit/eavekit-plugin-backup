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
from sqlalchemy import create_engine, text
from sunlatch.snapshots import b64

from eavekit_backup import __main__ as commands
from eavekit_backup import snapshots as b
from eavekit_backup.config import Ops
from eavekit_backup.notes import Notes

PG = os.environ.get("EAVEKIT_TEST_DB")
pytestmark = pytest.mark.skipif(not PG or not shutil.which("pg_dump"), reason="要有 PostgreSQL 和 pg_dump")


@pytest.fixture
def db():
    engine = create_engine(PG, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        for line in ("DROP SCHEMA public CASCADE", "CREATE SCHEMA public", "CREATE TABLE notes (text varchar)", "INSERT INTO notes VALUES ('备份我')"):
            conn.execute(text(line))
        conn.execute(text('CREATE TABLE "Odd name" (a int)'))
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
    assert got["name"] == name == "20261225-042000" and got["table_counts"] == {"Odd name": 0, "notes": 1}
    db.execute(text("DROP DATABASE IF EXISTS backup_restored"))
    db.execute(text("CREATE DATABASE backup_restored"))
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
        db.execute(text("DROP DATABASE backup_restored WITH (FORCE)"))


def test_temporary_tables_come_back_empty(ops, db):
    db.execute(text("CREATE UNLOGGED TABLE marks (tag text)"))
    db.execute(text("INSERT INTO marks VALUES ('过期就该没了')"))
    name = b.create(ops)["name"]
    assert "marks" not in b.drill(ops)["table_counts"]
    db.execute(text("DROP DATABASE IF EXISTS backup_restored"))
    db.execute(text("CREATE DATABASE backup_restored"))
    url = b.driver(PG).set(database="backup_restored")
    try:
        b.restore(ops, name, url.render_as_string(hide_password=False))
        engine = create_engine(url)
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM marks")) == 0
        engine.dispose()
    finally:
        db.execute(text("DROP DATABASE backup_restored WITH (FORCE)"))


def test_old_backups_counted_temporary_tables_too(ops, db, monkeypatch):
    """只升级了一半：备份是旧版做的，演练是新版做的。"""
    db.execute(text("CREATE UNLOGGED TABLE marks (tag text)"))
    db.execute(text("INSERT INTO marks VALUES ('临时的')"))
    with monkeypatch.context() as old:
        old.setattr(b, "_short", lambda conn: set())
        b.create(ops)
    assert b.drill(ops)["table_counts"]["marks"] == 1


def test_drill_notices_a_bad_backup(ops):
    b.create(ops)
    file = next(Path(ops.folder).glob("objects/*/*"))
    data = bytearray(file.read_bytes())
    data[len(data) // 2] ^= 1
    file.write_bytes(data)
    with pytest.raises(RuntimeError, match="坏了"):
        b.drill(ops)


def test_drill_never_touches_the_live_database(ops):
    b.create(ops)
    with pytest.raises(RuntimeError, match="正在用的库"):
        b.drill(replace(ops, drill=b.driver(PG).database))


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
    assert old["name"] == "20261201-000000" and old["size"] > 0 and old["before"] == "1" and old["at"] and "读不出来" in bad["bad"]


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
    assert "2 张表条数一致" in said and "完好" in said and "从版本 1 升级之前留的" in said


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
