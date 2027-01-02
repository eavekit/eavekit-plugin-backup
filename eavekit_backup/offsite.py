"""把备份传一份到别处。用 S3 接口，国内几家的对象存储都认。

备份文件本来就是加密的，这里不需要也拿不到备份密钥和数据库密码。
"""
import base64
import hashlib
import hmac
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

from sunlatch.snapshots import Repo

from .text import T

INDEX = "objects.idx"
AT_ONCE = 4  # 几个一起传，每个最大 4 MB
WAITS = (1, 5, 20)  # 传到一半本机在清理，隔几秒重来
FEW = 6  # 刚用上的头几天，一天里换掉一两份就过半了，不算出事


class Bucket:
    def __init__(self, address: str, region: str, key_id: str, key_secret: str, prefix: str = ""):
        self.address, self.region, self.key_id, self.key_secret = address.rstrip("/"), region, key_id, key_secret
        self.prefix = prefix.strip("/") + "/" if prefix.strip("/") else ""

    def _call(self, method: str, name: str = "", query: dict | None = None, body: bytes = b"") -> bytes:
        """按 AWS 签名第四版签名。有的云不认正文签名，所以另外带上 MD5，传坏了对方会拒收。"""
        where, now = urlsplit(self.address), datetime.now(UTC)
        path = f"{where.path}/{quote(name)}"
        asked = urlencode(sorted((query or {}).items()), quote_via=quote, safe="-_.~")
        day, stamp, digest = f"{now:%Y%m%d}", f"{now:%Y%m%dT%H%M%SZ}", "UNSIGNED-PAYLOAD"
        headers = {"host": where.netloc, "x-amz-content-sha256": digest, "x-amz-date": stamp}
        names, scope = ";".join(headers), f"{day}/{self.region}/s3/aws4_request"
        plain = "\n".join([method, path, asked, *(f"{k}:{v}" for k, v in headers.items()), "", names, digest])
        key = f"AWS4{self.key_secret}".encode()
        for part in scope.split("/"):
            key = hmac.digest(key, part.encode(), "sha256")
        sign = hmac.digest(key, "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(plain.encode()).hexdigest()]).encode(), "sha256").hex()
        headers["authorization"] = f"AWS4-HMAC-SHA256 Credential={self.key_id}/{scope}, SignedHeaders={names}, Signature={sign}"
        if method == "PUT":
            headers["content-md5"] = base64.b64encode(hashlib.md5(body, usedforsecurity=False).digest()).decode()
        ask = urllib.request.Request(f"{where.scheme}://{where.netloc}{path}{'?' + asked if asked else ''}", body if method == "PUT" else None, headers, method=method)
        try:
            with urllib.request.urlopen(ask, timeout=60) as got:
                return got.read()
        except urllib.error.HTTPError as e:
            code = (ET.fromstring(e.read() or b"<e/>").findtext("{*}Code") or "") if e.headers.get_content_type().endswith("xml") else ""
            raise RuntimeError(T("store.said", code=f"{e.code} {code}".strip())) from None
        except OSError as e:
            raise RuntimeError(T("store.lost")) from e

    def list(self) -> dict[str, int]:
        """已经有哪些文件，各多大。"""
        out, more = {}, {}
        while True:
            page = ET.fromstring(self._call("GET", query={"list-type": "2", "prefix": self.prefix, **more}))
            for item in page.iterfind("{*}Contents"):
                out[item.findtext("{*}Key").removeprefix(self.prefix)] = int(item.findtext("{*}Size"))
            if page.findtext("{*}IsTruncated") != "true":
                return out
            more = {"continuation-token": page.findtext("{*}NextContinuationToken")}

    def put(self, name: str, content: bytes) -> None:
        self._call("PUT", self.prefix + name, body=content)

    def get(self, name: str) -> bytes:
        return self._call("GET", self.prefix + name)

    def remove(self, name: str) -> None:
        self._call("DELETE", self.prefix + name)


def _together(job, names: list[str]) -> list:
    """几个一起传。有一个出错，还没开始的就不传了。"""
    with ThreadPoolExecutor(AT_ONCE) as pool:
        going = [pool.submit(job, name) for name in names]
        try:
            return [one.result() for one in going]
        except BaseException:
            pool.shutdown(cancel_futures=True)
            raise


class Changed(RuntimeError):
    """文件和索引对不上：正好在清理，或者真的坏了。"""


def send(folder: Path, bucket: Bucket) -> dict:
    """传一份到别处。这个账号只能读备份，锁不住本机，碰上清理就照新的索引重来，几次都对不上才算坏了。"""
    for wait in WAITS:
        try:
            return _send(folder, bucket)
        except Changed:
            time.sleep(wait)
    return _send(folder, bucket)


def _send(folder: Path, bucket: Bucket) -> dict:
    """只传那边没有的。先传数据块，再传清单，最后传索引，中途断了那边也不会有读不出来的备份。"""
    here, index = {}, (folder / INDEX).read_bytes() if (folder / INDEX).exists() else b""
    index = index[: index.rfind(b"\n") + 1]  # 本机可能正在往后面添，没写完的一行不要
    for line in index.decode().splitlines():
        name, size, digest = line.split()
        here[name] = (int(size), digest)
    if not any(name.startswith("snapshots/") for name in here):
        raise RuntimeError(T("none"))
    there = bucket.list()

    def one(name: str) -> None:
        try:
            content = (folder / name).read_bytes()
        except FileNotFoundError:
            content = b""
        if hashlib.sha256(content).hexdigest() != here[name][1]:
            raise Changed(T("changed", name=name))
        bucket.put(name, content)

    new = sorted(name for name, (size, _) in here.items() if there.get(name) != size)
    for first in (True, False):  # 数据块全到了才传清单
        _together(one, [name for name in new if name.startswith("objects/") == first])
    bucket.put(INDEX, index)  # 就传开头读到的那份，后来添的还没传
    old = sorted(there.keys() - here.keys() - {INDEX}, reverse=True)  # 先删清单再删数据块
    if len(old) > FEW and len(old) * 2 > len(there):  # 本机的备份多半出事了，不能跟着删
        raise RuntimeError(T("half", n=len(old)))
    for name in old:
        bucket.remove(name)
    return {"sent": len(new), "removed": len(old), "total": len(here),
            "names": sorted(name.removeprefix("snapshots/").removesuffix(".snap") for name in here if name.startswith("snapshots/"))}


def fetch(bucket: Bucket, folder: Path) -> int:
    """服务器没了的时候，从异地取回来，再用 restore 恢复。返回有几份备份。"""
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise RuntimeError("要放进一个空文件夹")  # i18n: 命令行
    root = folder.resolve()

    def one(name: str) -> None:
        file = (root / name).resolve()
        if not file.is_relative_to(root):
            raise RuntimeError(f"文件名不对：{name}")  # i18n: 命令行
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(bucket.get(name))

    _together(one, list(bucket.list()))
    repo = Repo(folder, None)
    if bad := repo.verify_cipher()["bad"]:
        raise RuntimeError(f"取回来的有 {len(bad)} 个文件不对：{'、'.join(bad[:5])}")  # i18n: 命令行
    if not (count := len(repo.snapshots())):
        raise RuntimeError("那边一份备份都没有，看看 prefix 和存储桶写对没有")  # i18n: 命令行
    return count
