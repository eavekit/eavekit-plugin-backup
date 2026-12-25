"""备份跑没跑好，站点看得出来；命令和配置文件。"""

import json
import sys
import time

import pytest

from eavekit_backup import __main__ as commands
from eavekit_backup.config import Offsite, Ops, load
from eavekit_backup.notes import NOTES, note


@pytest.fixture
def found(kit):
    def ask():
        (_, out), = kit.slot("monitor.checks", None)
        out.pop("backup disk", None)  # 跑测试的机器硬盘多满都行
        return {k.removeprefix("backup "): v for k, v in out.items()}

    return ask


def test_failed_then_fixed(found, site):
    folder = site.data_dir("backup")
    note(folder, "backup", False, "连不上数据库")
    assert found() == {"backup": "备份没成功：连不上数据库"}
    note(folder, "backup", True)
    assert found() == {}


def test_stopped_running(found, site):
    folder = site.data_dir("backup")
    for job, (_, longest) in NOTES.items():
        (folder / f"{job}.json").write_text(json.dumps({"at": time.time() - longest - 60, "ok": True}), "utf-8")
    assert set(found()) == set(NOTES) and "太久没跑" in found()["backup-check"]
    (folder / "backup.json").write_text("写到一半", "utf-8")
    assert "太久没跑" in found()["backup"]


def test_never_ran(found, kit):
    """刚装好不报；过了一天多还没跑过才报。没设置异地备份的不管。"""
    assert found() == {}
    kit.plugins[0].notes.started -= 27 * 3600
    assert set(found()) == {"backup"}
    kit.stop()
    kit.start()
    assert found() == {}  # 重新打开，从现在起算


def test_disk_almost_full(kit, monkeypatch):
    monkeypatch.setattr("eavekit_backup.notes.shutil.disk_usage", lambda _: type("Use", (), {"total": 100e9, "free": 5e9}))
    (_, out), = kit.slot("monitor.checks", None)
    assert "5.0 GB" in out["backup disk"]


def test_config_says_what_is_wrong(tmp_path):
    file = tmp_path / "ops.toml"
    file.write_text('backup = "postgresql://b"\nbackup_key = "k"\n[other]\nowner = "别的程序的"\n', "utf-8")
    assert load(Ops, file) == Ops("postgresql://b", "k")
    file.write_text('backpu = "x"\n', "utf-8")
    with pytest.raises(ValueError, match="backpu"):
        load(Ops, file)


def run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["eavekit-backup", *map(str, args)])
    commands.main()


def test_a_failed_command_is_noted(monkeypatch, tmp_path):
    (tmp_path / "off.toml").write_text(f'address = "https://x"\nregion = "r"\nkey_id = "i"\nkey_secret = "s"\nfolder = "{tmp_path}/none"\nstatus = "{tmp_path}"\n', "utf-8")
    with pytest.raises(RuntimeError, match="还没有备份"):
        run(monkeypatch, "--offsite", tmp_path / "off.toml", "send-backups")
    got = json.loads((tmp_path / "send-backups.json").read_text("utf-8"))
    assert got["ok"] is False and got["text"] == "本机还没有备份"
    assert load(Offsite, tmp_path / "off.toml").prefix == "backup"


def test_new_key(monkeypatch, capsys):
    run(monkeypatch, "new-backup-key")
    assert len(capsys.readouterr().out.strip()) >= 43
