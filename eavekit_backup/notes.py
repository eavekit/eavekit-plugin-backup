"""备份跑完记的那一笔。"""
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

from eavekit import Refuse

from .text import T, again, told

HOUR, DAY = 3600, 86_400
RETRY = 180  # 没备成的，隔三分钟再试
LONGEST = 1000  # 结果最多记多少字
GAP = 600  # 刚备过的，隔十分钟才能再点
# 备份、演练、异地备份各自跑完后，在共用的文件夹里记一笔。太久没记，说明定时任务没跑
NOTES = {"backup": (T("job.backup"), 26 * HOUR), "backup-check": (T("job.check"), 33 * DAY), "send-backups": (T("job.send"), 26 * HOUR)}


def leave(folder: str, name: str, what) -> None:
    """在共用的文件夹里放一份给站点看的。先写新文件再换名，读的人不会读到一半。"""
    if folder:
        handle, temp = tempfile.mkstemp(".part", dir=folder)
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(what, out, ensure_ascii=False)
        os.chmod(temp, 0o644)
        os.replace(temp, Path(folder) / f"{name}.json")


def note(folder: str, job: str, ok: bool, text: str = "", **more) -> None:
    """跑完记一笔，站点靠它知道备份好不好。text 存中文，其他语言在 said 里，旧版不看。"""
    text = text if len(text) <= LONGEST else text[:LONGEST - 1] + "…"
    leave(folder, job, {"at": int(time.time()), "ok": ok, "text": text, "said": told(text), **more})


def asked(file: str | Path, folder: str | Path) -> float | None:
    """站点上点了“现在备一次”还没跑：点的时间。只看文件的时间，不读里面写了什么；比现在还晚的是乱写的，不认。"""
    if not file:
        return None
    try:
        when = os.lstat(file).st_mtime
    except OSError:
        return None
    last = read(folder, "backup") or {"at": 0}
    return when if last.get("start", last["at"]) < when <= time.time() else None


def due(file: str | Path, folder: str | Path) -> bool:
    """点了，而且该跑了。间隔由命令自己守：站点被人拿下，一直改那个文件，也只能十分钟备一次，备不成时三分钟试一次。"""
    last = read(folder, "backup")
    return bool(asked(file, folder)) and not fresh(folder) and not (last and last["at"] > time.time() - RETRY)


def fresh(folder: str | Path) -> bool:
    """十分钟内刚备成过。"""
    last = read(folder, "backup")
    return bool(last and last["ok"] and last["at"] > time.time() - GAP)


def read(folder: str | Path, name: str):
    try:
        return json.loads((Path(folder) / f"{name}.json").read_text("utf-8"))
    except (FileNotFoundError, ValueError):
        return None


class Notes:
    def __init__(self, folder: Path, ask=lambda: "", away=lambda: True):
        """ask() 给出“现在备一次”写在哪个文件，空着就是没开。away() 是没有异地备份时要不要提醒。"""
        self.folder, self.started, self.ask, self.away = folder, time.time(), ask, away

    def items(self) -> list[dict]:
        """有哪些备份，新的在前。名单是备份的命令写下的，站点打不开备份。"""
        tried, sent = read(self.folder, "backup-check") or {}, read(self.folder, "sent")
        return [{**x, "checked": bool(tried.get("ok")) and tried.get("name") == x["name"], "sent": None if sent is None else x["name"] in sent}
                for x in reversed(read(self.folder, "list") or [])]

    def asked(self) -> float | None:
        return asked(self.ask(), self.folder)

    def please(self) -> float:
        """现在备一次。站点自己不能备份，只留个记号，由服务器上的定时任务来跑。"""
        if not (file := self.ask()):
            raise Refuse(T("ask.off"), 422)
        if self.asked() or fresh(self.folder):
            raise Refuse(T("ask.busy"), 409)
        try:
            Path(file).touch()
        except OSError:
            raise Refuse(T("ask.write", file=file), 503) from None
        return Path(file).stat().st_mtime

    def last(self) -> list[dict]:
        """每件事最近一次跑得怎样，给人看。没跑过的 at 是空的，late 是太久没跑。"""
        out = []
        for job, (name, _) in NOTES.items():
            got = read(self.folder, job) or {}
            out.append({"job": job, "name": name, "at": got["at"] * 1000 if got else None, "ok": got.get("ok"), "text": again(got.get("text", ""), got.get("said"))})
        late = self.check()
        return [{**x, "late": x["ok"] is not False and f"backup {x['job']}" in late} for x in out]

    def disk(self) -> dict[str, int]:
        use = shutil.disk_usage(self.folder)
        return {"free": use.free, "total": use.total}

    def check(self) -> dict[str, str]:
        out, now = {}, time.time()
        for job, (name, longest) in NOTES.items():
            try:
                got = json.loads((self.folder / f"{job}.json").read_text("utf-8"))
            except FileNotFoundError:
                if job == "send-backups":  # 没设置异地备份。本机备成过才说，不然一装好就催
                    if self.away() and (read(self.folder, "backup") or {}).get("ok"):
                        out["backup away"] = T("warn.away")
                    continue
                got = {"at": self.started, "ok": True}  # 刚装好，还没轮到它
            except ValueError:
                got = {"at": 0, "ok": True}
            if not got["ok"]:
                out[f"backup {job}"] = T("warn.failed", name=name, text=again(got["text"], got.get("said")))
            elif got["at"] < now - longest:
                out[f"backup {job}"] = T("warn.late", name=name)
        if (when := self.asked()) and when < now - 2 * GAP:  # 刚备过时点的，要先等够间隔
            out["backup asked"] = T("warn.asked")
        disk = self.disk()
        if disk["free"] < disk["total"] * 0.1:
            out["backup disk"] = T("warn.disk", free=f"{disk['free'] / 1e9:.1f}")
        return out
