"""备份。真正的备份、演练和异地备份是命令，见 __main__.py，由服务器定时跑；这里只负责发现它们没跑好。"""

import time

from eavekit import Permission, Plugin, Setting, i18n
from fastapi import APIRouter

from .notes import Notes
from .text import T


class Backup(Plugin):
    name = "backup"
    title = "备份"
    tags = ("数据", "安全")
    protocol = "0.1"
    version = "0.2.13"
    project = "eavekit/eavekit-plugin-backup"
    needs = ("storage",)
    permissions = (Permission("backup:read", T("perm.read"), T("plugin.title")), Permission("backup:run", T("perm.run"), T("plugin.title")))
    settings = (
        Setting("backup_ask", T("set.ask"), "", T("set.ask.help"), careful=True),
        Setting("backup_away", T("set.away"), True, T("set.away.help")),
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
            return {"jobs": i18n.local(self.notes.last()), "disk": self.notes.disk(),
                    "items": self.notes.items(), "asked": when and int(when * 1000), "can_ask": bool(self.notes.ask())}

        @api.post("/admin/backups/now")
        def now(db=self.kit.host.db(), me=self.kit.host.user("backup:run")):
            """现在备一次。只留个记号，服务器上的定时任务看到就跑"""
            when = self.notes.please()
            self.kit.host.audit(db, me, "backup.ask")
            db.commit()
            return {"asked": int(when * 1000)}

        return [api]
