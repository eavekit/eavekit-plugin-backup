"""MySQL 和 MariaDB 的导出、导入。用它们自带的命令，和 PostgreSQL 那边一样只读一份快照，不用停服务。"""

import re
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.engine import URL

SKIP = "不进备份"  # 表的说明写着这几个字的，是临时数据，只备份结构
END = b"-- Dump completed"
_ROW = re.compile(rb"INSERT INTO `((?:[^`]|``)+)` VALUES ")
_GRANT = re.compile(r"(GRANT|REVOKE) (.+?) ON (?:TABLE )?([`\"]?)((?:[^`\"]|``)+)\3\.\* (?:TO|FROM) ")
_OWNER = re.compile(rb"^(/\*!50003 CREATE\*/ )/\*!50017 DEFINER=`(?:[^`]|``)*`@`(?:[^`]|``)*`\*/ ")


def short(conn) -> set[str]:
    return set(conn.scalars(text("SELECT table_name FROM information_schema.tables WHERE table_schema = DATABASE() AND table_comment = :skip"), {"skip": SKIP}))


def _covers(pattern: str, base: str) -> bool:
    """授权里的库名可以写通配符：% 是任意多个字，_ 是任意一个字，前面加反斜杠的是字本身。"""
    parts = re.findall(r"\\.|.", pattern, re.S)
    return bool(re.fullmatch("".join({"%": ".*", "_": "."}.get(p) or re.escape(p[-1]) for p in parts), base, re.S))


def _may_dump_triggers(grants: list[str], base: str) -> bool:
    """看 SHOW GRANTS 的结果，有没有整个库的 TRIGGER 权限。直接写这个库名的授权比通配符的优先，和数据库的规矩一样。"""
    everywhere, exact, wild = False, [], []
    for line in grants:
        if not (m := _GRANT.match(line)):
            continue
        kind, rights, name = m[1], {r.strip().upper() for r in m[2].split(",")}, m[4].replace("``", "`")
        has = bool(rights & {"TRIGGER", "ALL PRIVILEGES", "ALL"})
        if kind == "REVOKE":  # MySQL 可以给了全部库，再单独收回一个
            if has and name == base:
                return False
        elif name == "*":
            everywhere |= has
        elif base in (name, re.sub(r"\\(.)", r"\1", name)):
            exact.append(has)
        elif _covers(name, base):
            wild.append(has)
    return everywhere or any(exact or wild)


def _check_triggers(conn) -> None:
    """没有 TRIGGER 权限时，导出命令和 information_schema 都看不到触发器，也不报错，数是数不出来的，只能看权限。"""
    base, ask = conn.scalar(text("SELECT DATABASE()")), "SHOW GRANTS"
    if not conn.dialect.is_mariadb and conn.dialect.server_version_info >= (8,):
        roles = conn.scalar(text("SELECT CURRENT_ROLE()"))
        if roles and roles != "NONE":  # 权限是从角色来的，要点名才会展开
            ask = "SHOW GRANTS FOR CURRENT_USER() USING " + roles.replace(":", r"\:")
    if not _may_dump_triggers(list(conn.scalars(text(ask))), base):
        raise RuntimeError(f"备份账号没有整个库的 TRIGGER 权限，备份里会缺少触发器，已停止。先执行 GRANT TRIGGER ON `{base}`.* TO 备份账号，再重新备份")


@contextmanager
def _login(u: URL, folder: str):
    """账号密码写在只有自己能读的临时文件里，不放进命令行，别的账号用 ps 看不到。"""
    say = lambda v: '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'
    where = {"socket": u.query["unix_socket"]} if "unix_socket" in u.query else {"host": u.host or "127.0.0.1", "port": u.port or 3306, "protocol": "TCP"}
    file = Path(folder) / "login.cnf"
    file.touch(0o600)
    file.write_text("[client]\n" + "".join(f"{k} = {say(v)}\n" for k, v in ({"user": u.username or "", "password": u.password or ""} | where).items()), "utf-8")
    try:
        yield f"--defaults-extra-file={file}"
    finally:
        file.unlink()


def _run(what: list[str], **more) -> None:
    done = subprocess.run(what, stderr=subprocess.PIPE, **more)
    if done.returncode:
        raise RuntimeError(f"{what[0]} 没成功：{done.stderr.decode(errors='replace').strip()[-500:]}")


def _tools(maria: bool) -> tuple[str, str]:
    """导出和导入各用哪个命令。MariaDB 的优先用它自己的，没有就用 mysql 开头的。"""
    names = ("mariadb-dump", "mariadb") if maria and shutil.which("mariadb-dump") else ("mysqldump", "mysql")
    if lost := [n for n in names if not shutil.which(n)]:
        raise RuntimeError(f"要先装上 {'、'.join(lost)}，版本不低于数据库")
    return names


def dump(u: URL, conn, file: Path) -> dict[str, int]:
    """整个库导出到 file，返回各表几条。条数就从导出的内容里数，一行一条，所以和备份一定对得上。"""
    tool, _ = _tools(conn.dialect.is_mariadb)
    _check_triggers(conn)
    base, skip = u.database or "", sorted(short(conn))
    tables = sorted(inspect(conn).get_table_names())
    said = subprocess.run([tool, "--version"], capture_output=True, text=True).stdout
    how = ["--single-transaction", "--quick", "--no-tablespaces", "--skip-extended-insert", "--hex-blob", "--triggers", "--default-character-set=utf8mb4", "--skip-dump-date",
           *([] if "MariaDB" in said else ["--set-gtid-purged=OFF", "--loose-column-statistics=0"])]  # 后一个：去问 MariaDB 没有的统计表，会停在那
    with _login(u, str(file.parent)) as login, file.open("wb") as out:
        _run([tool, login, *how, *(f"--ignore-table={base}.{t}" for t in skip), base], stdout=out)
        if skip:
            _run([tool, login, *how, "--no-data", base, *skip], stdout=out)
    counts, ends = {t: 0 for t in tables if t not in skip}, 0
    with file.open("rb") as rows:
        for row in rows:  # 文字里的换行导出时写成 \n，所以一条一定只占一行
            if m := _ROW.match(row):
                counts[m[1].replace(b"``", b"`").decode()] += 1
            ends += row.startswith(END)
    if ends != 1 + bool(skip):
        raise RuntimeError(f"{tool} 没有导完")
    return counts


def load(u: URL, maria: bool, source: Path) -> None:
    """导进一个空库。触发器写着原来是谁建的，换一个账号就建不了，所以去掉；MariaDB 开头那句别的版本不认识，也去掉。"""
    _, tool = _tools(maria)
    clean = source.with_name("sql")
    with source.open("rb") as old, clean.open("wb") as new:
        for row in old:
            if not row.startswith(b"/*M!999999"):
                new.write(_OWNER.sub(rb"\1", row))
    with _login(u, str(source.parent)) as login, clean.open("rb") as rows:
        _run([tool, login, "--default-character-set=utf8mb4", u.database or ""], stdin=rows, stdout=subprocess.DEVNULL)
