"""备份。真正的备份、演练和异地备份是命令，见 __main__.py，由服务器定时跑；这里只负责发现它们没跑好。"""

import time

from eavekit import Plugin

from .notes import Notes


class Backup(Plugin):
    name = "backup"
    title = "备份"
    protocol = "0.1"
    version = "0.1.0"
    needs = ("storage",)
    slots = {"monitor.checks": "troubles"}

    def setup(self, kit):
        self.kit, self.notes = kit, Notes(kit.host.data_dir("backup"))

    def start(self):
        self.notes.started = time.time()  # 从现在起算多久没备份，停用的那段不算

    def troubles(self, db):
        return self.notes.check()
