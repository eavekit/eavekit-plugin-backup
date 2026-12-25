"""备份跑完记的那一笔。"""
import json
import shutil
import time
from pathlib import Path

HOUR, DAY = 3600, 86_400
# 备份、演练、异地备份各自跑完后，在共用的文件夹里记一笔。太久没记，说明定时任务没跑
NOTES = {"backup": ("备份", 26 * HOUR), "backup-check": ("恢复演练", 33 * DAY), "send-backups": ("异地备份", 26 * HOUR)}


def note(folder: str, job: str, ok: bool, text: str = "") -> None:
    """跑完记一笔，站点靠它知道备份好不好。"""
    if folder:
        file = Path(folder) / f"{job}.json"
        temp = file.with_suffix(".part")
        temp.write_text(json.dumps({"at": int(time.time()), "ok": ok, "text": text[:300]}, ensure_ascii=False), "utf-8")
        temp.chmod(0o644)
        temp.replace(file)


class Notes:
    def __init__(self, folder: Path):
        self.folder, self.started = folder, time.time()

    def check(self) -> dict[str, str]:
        out, now = {}, time.time()
        for job, (name, longest) in NOTES.items():
            try:
                got = json.loads((self.folder / f"{job}.json").read_text("utf-8"))
            except FileNotFoundError:
                if job == "send-backups":  # 没设置异地备份
                    continue
                got = {"at": self.started, "ok": True}  # 刚装好，还没轮到它
            except ValueError:
                got = {"at": 0, "ok": True}
            if not got["ok"]:
                out[f"backup {job}"] = f"{name}没成功：{got['text']}"
            elif got["at"] < now - longest:
                out[f"backup {job}"] = f"{name}太久没跑了，看看服务器上的定时任务"
        disk = shutil.disk_usage(self.folder)
        if disk.free < disk.total * 0.1:
            out["backup disk"] = f"服务器硬盘快满了，还剩 {disk.free / 1e9:.1f} GB"
        return out
