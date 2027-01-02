"""备份的命令：python -m eavekit_backup backup。都在服务器上定时跑，用单独的账号，不经过站点。"""

import argparse
import fcntl
import os
import time
from pathlib import Path

from sunlatch.snapshots import b64

from . import offsite
from . import snapshots as b
from .config import Offsite, Ops, load
from .notes import due, leave, note
from .text import T


def add(jobs) -> None:
    """把命令加到一个 argparse 的子命令里，站点有自己的命令行时也能用。要有 --ops 和 --offsite 两个参数。"""
    for name, run, text in (
        ("new-backup-key", new_key, "生成配置里的 backup_key"),  # i18n: 命令行
        ("backup", backup, "备份一次，并清理太旧的备份"),  # i18n: 命令行
        ("backup-check", check, "把最新的备份恢复到临时库，核对条数"),  # i18n: 命令行
        ("backups", show, "列出有哪些备份"),  # i18n: 命令行
        ("check-backup", look, "看一份备份全不全，不碰数据库"),  # i18n: 命令行
        ("restore", restore, "恢复到一个空库"),  # i18n: 命令行
        ("send-backups", send, "把备份传一份到别处"),  # i18n: 命令行
        ("fetch-backups", fetch, "从别处把备份取回来"),  # i18n: 命令行
    ):
        one = jobs.add_parser(name, help=text)
        one.set_defaults(run=run)
        if run is backup:
            one.add_argument("--before", default="", metavar="版本", help="升级前用：这份单独留住，退回这个版本时用它")  # i18n: 命令行
            one.add_argument("--if-asked", default="", metavar="文件", help="仅在后台点击“立即备份”后执行，文件为站点的 backup_ask")  # i18n: 命令行
        if run in (look, restore):
            one.add_argument("name", nargs="?", default="", help="哪一份，比如 20261225-042000；不写就用最新的")  # i18n: 命令行
            one.add_argument("--before", default="", metavar="版本", help="用从这个版本升级之前留的那份")  # i18n: 命令行
        if run is restore:
            one.add_argument("--to", default="", metavar="库名", help="恢复到哪个库，不写就是 owner 指的那个")  # i18n: 命令行
        if run is fetch:
            one.add_argument("to", type=Path, help="放到哪个空文件夹")  # i18n: 命令行


def noted(folder: str, job: str, work) -> None:
    """不管成没成都记一笔，站点看到没成会提醒。start 是开始的时间：跑到一半时点的“现在备一次”不算做过。"""
    start = time.time()
    try:
        said, more = work()
    except (Exception, SystemExit) as e:
        why = e.args[0] if e.args and isinstance(e.args[0], str) else str(e)  # str(e) 只剩中文，所以先看原来那句
        note(folder, job, False, why or type(e).__name__, start=start)
        raise
    note(folder, job, True, said, start=start, **more)
    print(said)


def new_key(_) -> None:
    print(b64(os.urandom(32)))


def skipped(tables: list[str]) -> dict:
    """写明哪些表没有备份内容，误写了说明的才看得出来。"""
    return {"empty": "some" if tables else "none", "n": len(tables), "tables": tables}


def backup(args) -> None:
    ops = load(Ops, args.ops)

    def work():
        done = b.create(ops)
        if args.before:
            b.keep_before(ops, args.before, done["name"])
        gone = b.library(ops).prune(b.KEEP)["removed"]
        leave(ops.status, "list", b.listed(ops))
        return T("done.backup", name=done["name"], size=round(done["files"][0]["size"] / 1024), gone=gone, **skipped(done["empty"])), {}

    if not args.if_asked:
        with b.locked(ops):
            noted(ops.status, "backup", work)
        return
    if not ops.status:
        raise SystemExit("配置里没写 status，不知道点过的备过没有")  # i18n: 命令行
    if due(args.if_asked, ops.status):
        try:
            with b.locked(ops, fcntl.LOCK_EX | fcntl.LOCK_NB):
                if due(args.if_asked, ops.status):  # 刚才那一下别的可能备过了
                    noted(ops.status, "backup", work)
        except BlockingIOError:  # 别的正在跑，下一分钟再来，不排队
            pass


def check(args) -> None:
    ops = load(Ops, args.ops)

    def work():
        with b.locked(ops, fcntl.LOCK_SH):
            broken = b.library(ops).verify_cipher()["bad"]
            got = b.drill(ops)
        if broken:
            raise SystemExit(T("check.old", name=got["name"], n=len(broken), files=broken[:5]))
        return T("done.check", name=got["name"], count=len(got["table_counts"]), **skipped(got["empty"])), {"name": got["name"]}

    noted(ops.status, "backup-check", work)


def note_of(x: dict) -> str:
    return (f"  从版本 {x['before']} 升级之前留的" if x["before"] else "") + (f"  {x['bad']}" if x["bad"] else "")  # i18n: 命令行


def show(args) -> None:
    ops = load(Ops, args.ops)
    with b.locked(ops, fcntl.LOCK_SH):
        items = b.listed(ops)
    print("\n".join(f"{x['name']}  {x['size'] / 1024:.0f} KB{note_of(x)}" for x in items) or "还没有备份")  # i18n: 命令行


def look(args) -> None:
    ops = load(Ops, args.ops)
    with b.locked(ops, fcntl.LOCK_SH):
        name = b.pick(ops, args.name, args.before)
        b.intact(ops, name)
    print(f"备份 {name} 完好")  # i18n: 命令行


def restore(args) -> None:
    ops = load(Ops, args.ops)
    if not ops.owner:
        raise SystemExit("未配置 owner，无法确定恢复位置")  # i18n: 命令行
    url = b.driver(ops.owner).set(database=args.to).render_as_string(hide_password=False) if args.to else ops.owner
    with b.locked(ops, fcntl.LOCK_SH):
        got = b.restore(ops, b.pick(ops, args.name, args.before), url)
    print(f"已恢复到 {got['name']} 的数据")  # i18n: 命令行


def _bucket(args) -> tuple[Offsite, offsite.Bucket]:
    c = load(Offsite, args.offsite)
    return c, offsite.Bucket(c.address, c.region, c.key_id, c.key_secret, c.prefix)


def send(args) -> None:
    config, bucket = _bucket(args)

    def work():
        done = offsite.send(Path(config.folder), bucket)
        leave(config.status, "sent", done["names"])
        return T("done.send", sent=done["sent"], removed=done["removed"], total=done["total"]), {}

    noted(config.status, "send-backups", work)


def fetch(args) -> None:
    print(f"取回来 {offsite.fetch(_bucket(args)[1], args.to)} 份备份，都核对过")  # i18n: 命令行


def main() -> None:
    parser = argparse.ArgumentParser(prog="eavekit-backup")
    parser.add_argument("--ops", default="ops.toml", help="备份和恢复用的配置")  # i18n: 命令行
    parser.add_argument("--offsite", default="offsite.toml", help="异地备份用的配置")  # i18n: 命令行
    add(parser.add_subparsers(dest="job", required=True))
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
