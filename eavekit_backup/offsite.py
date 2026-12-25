"""把备份传一份到别处。用 S3 接口，国内几家的对象存储都认。

备份文件本来就是加密的，这里不需要也拿不到备份密钥和数据库密码。
"""
import base64
import hashlib
import hmac
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

from sunlatch.snapshots import Repo

INDEX = "objects.idx"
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
            raise RuntimeError(f"对象存储回了 {e.code} {code}".strip()) from None
        except OSError as e:
            raise RuntimeError("连不上对象存储") from e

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


def send(folder: Path, bucket: Bucket) -> dict:
    """只传那边没有的。先传数据块，再传清单，最后传索引，中途断了那边也不会有读不出来的备份。"""
    here = {}
    for line in (folder / INDEX).read_text("utf-8").splitlines() if (folder / INDEX).exists() else ():
        name, size, digest = line.split()
        here[name] = (int(size), digest)
    if not any(name.startswith("snapshots/") for name in here):
        raise RuntimeError("本机还没有备份")
    there, sent = bucket.list(), 0
    for name, (size, digest) in sorted(here.items()):  # objects 排在 snapshots 前面
        if there.get(name) == size:
            continue
        content = (folder / name).read_bytes() if (folder / name).exists() else b""
        if hashlib.sha256(content).hexdigest() != digest:
            raise RuntimeError(f"本机的备份文件 {name} 坏了，没有往外传")
        bucket.put(name, content)
        sent += 1
    bucket.put(INDEX, (folder / INDEX).read_bytes())
    old = sorted(there.keys() - here.keys() - {INDEX}, reverse=True)  # 先删清单再删数据块
    if len(old) > FEW and len(old) * 2 > len(there):  # 本机的备份多半出事了，不能跟着删
        raise RuntimeError(f"异地有 {len(old)} 个文件本机没有，超过一半，没有删。先看看本机的备份是不是丢了")
    for name in old:
        bucket.remove(name)
    return {"sent": sent, "removed": len(old), "total": len(here)}


def fetch(bucket: Bucket, folder: Path) -> int:
    """服务器没了的时候，从异地取回来，再用 restore 恢复。返回有几份备份。"""
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise RuntimeError("要放进一个空文件夹")
    for name in bucket.list():
        file = (folder / name).resolve()
        if not file.is_relative_to(folder.resolve()):
            raise RuntimeError(f"文件名不对：{name}")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(bucket.get(name))
    repo = Repo(folder, None)
    if bad := repo.verify_cipher()["bad"]:
        raise RuntimeError(f"取回来的有 {len(bad)} 个文件不对：{'、'.join(bad[:5])}")
    if not (count := len(repo.snapshots())):
        raise RuntimeError("那边一份备份都没有，看看 prefix 和存储桶写对没有")
    return count
