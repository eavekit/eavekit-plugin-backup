"""备份。真正的备份、演练和异地备份是命令，见 __main__.py，由服务器定时跑；这里只负责发现它们没跑好。"""

import time

from eavekit import Permission, Plugin, Setting
from fastapi import APIRouter

from .notes import Notes


class Backup(Plugin):
    name = "backup"
    title = "备份"
    tags = ("数据", "安全")
    protocol = "0.1"
    version = "0.2.10"
    project = "eavekit/eavekit-plugin-backup"
    needs = ("storage",)
    permissions = (Permission("backup:read", "查看备份状态", "备份"), Permission("backup:run", "立即备份", "备份"))
    settings = (
        Setting("backup_ask", "“立即备份”的请求文件", "", "站点有写入权限的文件；留空则不启用", careful=True),
        Setting("backup_away", "未配置异地备份时提醒", True, "硬盘损坏时，本机备份会与数据一同丢失。已用其他方式异地保存的，可以关闭"),
    )
    slots = {"monitor.checks": "troubles"}

    def setup(self, kit):
        self.kit, self.notes = kit, Notes(kit.host.data_dir("backup"), lambda: kit.host.setting("backup_ask"), lambda: kit.host.setting("backup_away"))

    def start(self):
        self.notes.started = time.time()  # 从现在起算多久没备份，停用的那段不算

    def troubles(self, db):
        return self.notes.check()

    def routers(self):
        api = APIRouter()

        @api.get("/admin/backups")
        def last(me=self.kit.host.user("backup:read")):
            """备份、演练、异地备份最近一次怎样，有哪些备份，硬盘还剩多少"""
            when = self.notes.asked()
            return {"jobs": self.notes.last(), "disk": self.notes.disk(), "items": self.notes.items(), "asked": when and int(when * 1000), "can_ask": bool(self.notes.ask())}

        @api.post("/admin/backups/now")
        def now(db=self.kit.host.db(), me=self.kit.host.user("backup:run")):
            """现在备一次。只留个记号，服务器上的定时任务看到就跑"""
            when = self.notes.please()
            self.kit.host.audit(db, me, "backup.ask")
            db.commit()
            return {"asked": int(when * 1000)}

        return [api]
