"""备份跑没跑好，站点看得出来；命令和配置文件。"""

import json
import os
import sys
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from eavekit_backup import __main__ as commands
from eavekit_backup.config import Offsite, Ops, load
from eavekit_backup.notes import NOTES, due, leave, note
from eavekit_backup.text import T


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
    assert found() == {"backup": "备份失败：连不上数据库"}
    note(folder, "backup", True)
    note(folder, "send-backups", True)
    assert found() == {}


def test_only_on_this_machine(found, site):
    """本机备成了，却没往别处传过，一直提醒；传过一次，或者站点说不用，就不说了。"""
    folder = site.data_dir("backup")
    note(folder, "backup", False, "连不上数据库")
    assert set(found()) == {"backup"}  # 本机都没备成，先管这个
    note(folder, "backup", True)
    assert found() == {"away": "未配置异地备份。服务器损坏时，备份会与数据一同丢失"}
    site.stored["backup_away"] = False
    assert found() == {}
    site.stored["backup_away"] = True
    note(folder, "send-backups", False, "连不上对象存储")
    assert set(found()) == {"send-backups"}
    note(folder, "send-backups", True)
    assert found() == {}


def test_stopped_running(found, site):
    folder = site.data_dir("backup")
    for job, (_, longest) in NOTES.items():
        (folder / f"{job}.json").write_text(json.dumps({"at": time.time() - longest - 60, "ok": True}), "utf-8")
    assert set(found()) == set(NOTES) and "长时间未执行" in found()["backup-check"]
    (folder / "backup.json").write_text("写到一半", "utf-8")
    assert "长时间未执行" in found()["backup"]


def test_never_ran(found, kit):
    """刚装好不报；过了一天多还没跑过才报。"""
    assert found() == {}
    kit.plugins[0].notes.started -= 27 * 3600
    assert set(found()) == {"backup"}
    kit.stop()
    kit.start()
    assert found() == {}  # 重新打开，从现在起算


def test_page_shows_the_last_run(client, site, kit):
    jobs = lambda: {x.pop("job"): x for x in client.get("/admin/backups").json()["jobs"]}
    assert jobs()["backup"] == {"name": "备份", "at": None, "ok": None, "text": "", "late": False}
    note(site.data_dir("backup"), "backup", True, "20261225-042000，12 KB")
    note(site.data_dir("backup"), "send-backups", False, "连不上对象存储")
    kit.plugins[0].notes.started -= 40 * 86_400
    got = jobs()
    assert got["backup"]["ok"] and "12 KB" in got["backup"]["text"] and abs(got["backup"]["at"] / 1000 - time.time()) < 60
    assert got["send-backups"]["ok"] is False and not got["send-backups"]["late"] and got["backup-check"]["late"]
    assert client.get("/admin/backups").json()["disk"]["total"] > 0


@pytest.mark.parametrize("can,status", [(None, 401), ("", 403), ("backup:read", 200)])
def test_who_may(client, can, status):
    del client.headers["x-can"]
    assert client.get("/admin/backups", headers={} if can is None else {"x-can": can}).status_code == status


def test_back_up_now(client, site, kit, found, tmp_path):
    folder, ask = site.data_dir("backup"), tmp_path / "ask"
    please = lambda can="backup:run": client.post("/admin/backups/now", headers={"x-can": can}).status_code
    page = lambda: client.get("/admin/backups").json()
    assert please() == 422 and not page()["can_ask"] and please("backup:read") == 403
    site.stored["backup_ask"] = str(tmp_path / "none/ask")
    assert please() == 503
    site.stored["backup_ask"] = str(ask)
    note(folder, "backup", True)
    assert please() == 409  # 刚备过
    note(folder, "backup", False, "没成")
    data = json.loads((folder / "backup.json").read_text("utf-8"))
    (folder / "backup.json").write_text(json.dumps({**data, "at": data["at"] - 60}), "utf-8")
    assert please() == 200 and page()["asked"] and page()["can_ask"] and please() == 409  # 上次没成，马上能再来；等着的时候不能再点
    assert set(found()) == {"backup"}
    os.utime(ask, (time.time() - 1300,) * 2)
    (folder / "backup.json").write_text(json.dumps({**data, "at": time.time() - 9000, "ok": True}), "utf-8")
    assert "长时间未执行" in found()["asked"]
    note(folder, "backup", True)
    assert page()["asked"] is None and "asked" not in found()


def test_the_command_keeps_its_own_pace(client, site, tmp_path):
    """记号的时间是站点写的，不能信：写到以后的不认，刚备成过就先等着。"""
    folder, ask, now = site.data_dir("backup"), tmp_path / "ask", time.time()
    site.stored["backup_ask"] = str(ask)
    ask.touch()
    assert due(ask, folder)
    os.utime(ask, (now + 9000,) * 2)
    assert not due(ask, folder) and client.get("/admin/backups").json()["asked"] is None
    assert client.post("/admin/backups/now", headers={"x-can": "backup:run"}).status_code == 200 and due(ask, folder)
    os.utime(ask, (now - 5,) * 2)
    note(folder, "backup", True, start=now - 9)  # 跑到一半时点的，那份里没有刚改的
    assert client.get("/admin/backups").json()["asked"] and not due(ask, folder)
    last = json.loads((folder / "backup.json").read_text("utf-8"))
    os.utime(ask, (now - 705,) * 2)
    (folder / "backup.json").write_text(json.dumps({**last, "at": now - 700, "start": now - 709}), "utf-8")
    assert due(ask, folder)
    (folder / "backup.json").write_text(json.dumps({**last, "at": now - 700, "start": now - 701}), "utf-8")
    assert not due(ask, folder)
    ask.touch()
    for ago in (170, 190):  # 一直备不成，也不会每分钟都试
        (folder / "backup.json").write_text(json.dumps({**last, "ok": False, "at": now - ago, "start": now - ago}), "utf-8")
        assert due(ask, folder) == (ago > 180)


def test_list_and_offsite(client, site):
    folder = site.data_dir("backup")
    assert client.get("/admin/backups").json()["items"] == []
    leave(folder, "list", [{"name": n, "at": 1, "size": 2, "before": "", "bad": ""} for n in ("a", "b")])
    leave(folder, "sent", ["a"])
    note(folder, "backup-check", True, "", name="b")
    assert [(x["name"], x["checked"], x["sent"]) for x in client.get("/admin/backups").json()["items"]] == [("b", True, False), ("a", False, True)]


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
    assert got["ok"] is False and got["text"] == "还没有备份"
    assert load(Offsite, tmp_path / "off.toml").prefix == "backup"


def test_new_key(monkeypatch, capsys):
    run(monkeypatch, "new-backup-key")
    assert len(capsys.readouterr().out.strip()) >= 43


def test_in_english(site, kit, monkeypatch, tmp_path):
    """命令记下的中文，英文放在旁边。旧版本记下的只有中文，照样显示。"""
    site.languages = ("zh-CN", "en")
    folder = site.data_dir("backup")
    monkeypatch.setattr(commands.offsite, "send", lambda *_: (_ for _ in ()).throw(RuntimeError(T("half", n=8))))
    (tmp_path / "off.toml").write_text(f'address = "https://x"\nregion = "r"\nkey_id = "i"\nkey_secret = "s"\nfolder = "{tmp_path}/none"\nstatus = "{folder}"\n', "utf-8")
    with pytest.raises(RuntimeError):
        run(monkeypatch, "--offsite", tmp_path / "off.toml", "send-backups")
    leave(folder, "backup", {"at": 1, "ok": False, "text": "以前的"})
    app = FastAPI()
    app.include_router(kit.router())
    jobs = TestClient(app, headers={"x-can": "backup:read", "accept-language": "en"}).get("/admin/backups").json()["jobs"]
    assert [j["name"] for j in jobs] == ["Backup", "Restore drill", "Off-site backup"]
    assert jobs[0]["text"] == "以前的" and jobs[2]["text"].startswith("Nothing was removed: 8 off-site files are missing")
