"""两份配置文件，都只给命令用，平时运行的站点读不到。"""

import tomllib
from dataclasses import dataclass, fields
from pathlib import Path


@dataclass(frozen=True)
class Ops:
    """备份、演练和恢复用。"""

    backup: str  # 只能读数据、能建临时库的账号
    backup_key: str  # 丢了就打不开备份，要另外抄一份放在服务器以外
    owner: str = ""  # 能建表的账号，只有恢复时用
    folder: str = "backups"
    status: str = ""  # 跑完在这里记一笔，站点据此提醒，就是站点给这个插件的目录
    drill: str = "backup_drill"  # 演练用的临时库叫什么，会先删掉同名的，不能是正在用的库
    hours: int = 8  # 备份按哪个时区算一天，比 UTC 早几小时


@dataclass(frozen=True)
class Offsite:
    """异地备份用，里面没有数据库密码和备份密钥。"""

    address: str  # 存储桶的地址
    region: str
    key_id: str
    key_secret: str
    prefix: str = "backup"
    folder: str = "backups"
    status: str = ""


def load(cls, path):
    """多写或写错名字的不放过，免得以为生效了。别的程序也用这份文件时，把自己的写在 [other] 里。"""
    data = tomllib.loads(Path(path).read_text("utf-8"))
    data.pop("other", None)
    if unknown := set(data) - {f.name for f in fields(cls)}:
        raise ValueError(f"{path} 里有不认识的项：{'、'.join(sorted(unknown))}")  # i18n: 命令行
    return cls(**data)
