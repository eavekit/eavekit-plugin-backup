"""备份、恢复和演练。加密、去重和清理用 SunLatch 的快照库，没有恢复过的备份不算数。"""
import fcntl
import json
import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine, inspect, make_url, text
from sunlatch.snapshots import Repo, parse_key

from . import mysql
from .text import T

KEEP = {"daily": 7, "weekly": 4, "monthly": 6}  # 每天、每周、每月各留最近几份


def driver(url: str):
    u = make_url(url)
    if not u.drivername.startswith(("mysql", "mariadb")):
        return u.set(drivername="postgresql+psycopg")
    return u.set(drivername="mysql+pymysql").update_query_dict({"charset": "utf8mb4"})


def is_mysql(u) -> bool:
    return u.drivername == "mysql+pymysql"


def _tool(name: str, url: str, *args: str) -> None:
    u = driver(url)
    where = {"PGHOST": u.host or str(u.query.get("host", "")), "PGPORT": str(u.port or 5432), "PGDATABASE": u.database or ""}
    env = {**os.environ, **where, "PGUSER": u.username or "", "PGPASSWORD": u.password or ""}
    done = subprocess.run([name, *args], env=env, capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(T("tool.failed", tool=name, said=done.stderr.strip()[-500:]))


def _drop_new_settings(source: Path, target: Path) -> None:
    """17 以上的工具在开头写一句 transaction_timeout，旧一些的数据库不认识。只去掉开头这一句，数据里有同样的字也不动。"""
    with source.open("rb") as old, target.open("wb") as new:
        for row in old:
            if row == b"SET transaction_timeout = 0;\n":
                break
            new.write(row)
            if row.startswith((b"CREATE ", b"COPY ")):
                break
        shutil.copyfileobj(old, new)


def _counts(conn) -> dict[str, int]:
    """各表几条。_short 里的表备份不带内容，也就不数。"""
    quote = conn.dialect.identifier_preparer.quote
    return {t: conn.scalar(text(f"SELECT count(*) FROM {quote(t)}")) for t in sorted(set(inspect(conn).get_table_names()) - _short(conn))}


def _short(conn) -> set[str]:
    """只备份结构的表：说明写着“不进备份”的，和 PostgreSQL 上不记日志的（UNLOGGED）。"""
    if conn.dialect.name == "mysql":
        return mysql.short(conn)
    return set(conn.scalars(text("SELECT relname FROM pg_class WHERE relkind IN ('r', 'p') AND relnamespace = current_schema()::regnamespace"
                                 " AND (relpersistence = 'u' OR obj_description(oid, 'pg_class') = :skip)"), {"skip": mysql.SKIP}))


def _without(conn) -> list[str]:
    """叫 pg_dump 不带这些表的内容。它把名字当通配符看，加上双引号才是原样。"""
    quote = lambda name: '"' + name.replace('"', '""') + '"'
    schema = conn.scalar(text("SELECT current_schema()"))
    return [f"--exclude-table-data={quote(schema)}.{quote(t)}" for t in sorted(_short(conn))]


def library(ops) -> Repo:
    folder = Path(ops.folder)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    return Repo(folder, parse_key(ops.backup_key))


@contextmanager
def locked(ops, how: int = fcntl.LOCK_EX):
    """备份和清理一次只跑一个，不然一个会删掉另一个刚写的数据块。只读不写的用 LOCK_SH，彼此不用等。"""
    library(ops)
    try:
        file = os.open(Path(ops.folder) / ".lock", os.O_RDONLY | os.O_CREAT, 0o600)
    except OSError:
        if how != fcntl.LOCK_SH:
            raise
        yield  # 从只读的文件夹里恢复，建不了锁
        return
    try:
        fcntl.flock(file, how)
        yield
    finally:
        os.close(file)


def newest(repo: Repo) -> str:
    names = repo.snapshots()
    if not names:
        raise RuntimeError(T("none"))
    return names[-1]


def before(ops) -> dict[str, str]:
    """升级前留的备份：{升级前的版本号: 备份名}。"""
    file = Path(ops.folder) / "before.json"
    return json.loads(file.read_text("utf-8")) if file.exists() else {}


def keep_before(ops, version: str, name: str) -> None:
    """升级前的备份不跟着每天的清理删，只留最近三个版本的。"""
    repo, all = library(ops), before(ops)
    all.pop(version, None)
    kept = dict([*all.items(), (version, name)][-3:])
    repo.set_frozen(repo.frozen() - set(before(ops).values()) | set(kept.values()))
    part = Path(ops.folder) / "before.part"
    part.write_text(json.dumps(kept), "utf-8")
    part.replace(part.with_name("before.json"))


def pick(ops, name: str = "", version: str = "") -> str:
    """要用哪一份：写了名字就是它，写了版本就是升级前留的那份，都没写就是最新的。"""
    if version and not name and not (name := before(ops).get(version, "")):
        raise RuntimeError(f"没有从版本 {version} 升级之前留的备份，要写明用哪一份")  # i18n: 命令行
    names = library(ops).snapshots()
    if name and name not in names:
        raise RuntimeError(f"没有 {name} 这份备份，有的是：{'、'.join(names[-10:])}")  # i18n: 命令行
    return name or newest(library(ops))


def listed(ops) -> list[dict]:
    """有哪些备份，旧的在前。读不出来的也列着，写明原因。"""
    repo, kept, out = library(ops), {name: version for version, name in before(ops).items()}, []
    for name in repo.snapshots():
        one = {"name": name, "at": None, "size": 0, "before": kept.get(name, ""), "bad": ""}
        try:
            head = repo.load_snapshot(name)
            one |= {"at": int(head["created"] * 1000) if "created" in head else None, "size": sum(f["size"] for f in head["files"])}
        except Exception as e:  # 一份坏了不影响看别的
            one["bad"] = f"无法读取（{type(e).__name__}），文件已损坏或 backup_key 不匹配"  # i18n: 命令行
        out.append(one)
    return out


def intact(ops, name: str) -> None:
    """不碰数据库，只看这份备份解不解得开、全不全。"""
    with tempfile.TemporaryDirectory() as temp:
        if bad := library(ops).restore(name, Path(temp))["bad"]:
            raise RuntimeError(f"备份 {name} 已损坏：{'；'.join(bad)}")  # i18n: 命令行


def create(ops, now: datetime | None = None) -> dict:
    """在线备份，不用停服务。条数和数据是同一刻的，演练时要一条不差。empty 是只备份了结构的表。"""
    repo, now = library(ops), now or datetime.now(timezone(timedelta(hours=ops.hours)))
    engine = create_engine(driver(ops.backup)).execution_options(isolation_level="REPEATABLE READ")
    with tempfile.TemporaryDirectory() as temp, engine.begin() as conn:
        dump = Path(temp) / "dump"
        if is_mysql(engine.url):
            counts = mysql.dump(engine.url, conn, dump)
        else:
            snapshot, counts = conn.scalar(text("SELECT pg_export_snapshot()")), _counts(conn)
            _tool("pg_dump", ops.backup, "--format=custom", "--no-owner", "--no-acl", "--no-unlogged-table-data", *_without(conn), f"--snapshot={snapshot}", f"--file={dump}")
        empty = sorted(_short(conn))
        done = repo.take(f"{now:%Y%m%d-%H%M%S}", [("dump", dump)], required=["dump"], created=now.timestamp(), table_counts=counts)
    engine.dispose()
    return {**done, "empty": empty}


def restore(ops, name: str, url: str) -> dict:
    """恢复到一个空库里，返回备份时记下的信息。"""
    with tempfile.TemporaryDirectory() as temp:
        got = library(ops).restore(name, Path(temp))
        if got["bad"]:
            raise RuntimeError(T("damaged", name=name, why="; ".join(got["bad"])))
        with (Path(temp) / "dump").open("rb") as file:
            postgres = file.read(5) == b"PGDMP"
        if postgres is is_mysql(driver(url)):
            raise RuntimeError(T("other.kind", name=name, kind="pg" if postgres else "my"))
        if not postgres:
            return _load(url, Path(temp), got["manifest"])
        _tool("pg_restore", url, "--no-owner", "--no-acl", f"--file={temp}/all.sql", f"{temp}/dump")
        _drop_new_settings(Path(temp) / "all.sql", Path(temp) / "sql")
        _tool("psql", url, "--no-psqlrc", "--quiet", "--single-transaction", "--set=ON_ERROR_STOP=1", f"--file={temp}/sql")
    return got["manifest"]


def _load(url: str, temp: Path, head: dict) -> dict:
    engine = create_engine(driver(url))
    with engine.connect() as conn:
        if inspect(conn).get_table_names():  # 它建表撤不回来，也不管原来有没有，所以只往空库里放
            raise RuntimeError(T("not.empty"))
        maria = conn.dialect.is_mariadb
    engine.dispose()
    mysql.load(driver(url), maria, temp / "dump")
    return head


def drill(ops) -> dict:
    """把最新的备份恢复到临时库，逐表核对条数，再删掉临时库。empty 是只备份了结构、没有核对的表。"""
    name, temp = newest(library(ops)), driver(ops.backup).set(database=ops.drill)
    if ops.drill == driver(ops.backup).database:
        raise RuntimeError(T("drill.same"))
    admin = create_engine(driver(ops.backup), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        drill = conn.dialect.identifier_preparer.quote(ops.drill)
        conn.execute(text(f"DROP DATABASE IF EXISTS {drill}"))
        conn.execute(text(f"CREATE DATABASE {drill} " + ("CHARACTER SET utf8mb4 COLLATE utf8mb4_bin" if is_mysql(temp) else "TEMPLATE template0")))
        try:
            head = restore(ops, name, temp.render_as_string(hide_password=False))
            engine = create_engine(temp)
            with engine.connect() as copy:
                found, short = _counts(copy), _short(copy)
            engine.dispose()
        finally:
            conn.execute(text(f"DROP DATABASE IF EXISTS {drill}" + ("" if is_mysql(temp) else " WITH (FORCE)")))
    admin.dispose()
    then = {t: n for t, n in head["table_counts"].items() if t not in short}  # 0.2.1 以前的备份连临时表也数了
    if found != then:
        raise RuntimeError(T("drill.counts", then=str(then), found=str(found)))
    return {**head, "empty": sorted(short - set(head["table_counts"]))}
