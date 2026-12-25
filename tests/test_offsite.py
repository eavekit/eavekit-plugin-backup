"""异地备份。这里用内存里的假存储；签名另外对着真的 MinIO 试过。"""
import pytest
from sunlatch.snapshots import Repo

from eavekit_backup.offsite import INDEX, fetch, send


class FakeBucket:
    def __init__(self):
        self.files, self.order = {}, []

    def list(self):
        return {k: len(v) for k, v in self.files.items()}

    def put(self, name, content):
        self.files[name] = content
        self.order.append(name)

    def get(self, name):
        return self.files[name]

    def remove(self, name):
        del self.files[name]


@pytest.fixture
def repo(tmp_path):
    repo = Repo(tmp_path / "here", b"k" * 32)
    for i in range(3):
        add(repo, tmp_path, i)
    return repo


def add(repo, tmp_path, i):
    (tmp_path / "dump").write_bytes(f"第 {i} 天".encode())
    repo.take(f"2026010{i + 1}-040000", [("dump", tmp_path / "dump")])


def test_send_then_fetch(repo, tmp_path):
    bucket = FakeBucket()
    assert send(repo.root, bucket)["sent"] == 6
    assert bucket.order[0].startswith("objects/") and bucket.order[-2].startswith("snapshots/") and bucket.order[-1] == INDEX
    assert send(repo.root, bucket)["sent"] == 0
    assert fetch(bucket, tmp_path / "back") == 3
    got = Repo(tmp_path / "back", b"k" * 32).restore("20260102-040000", tmp_path / "out")
    assert not got["bad"] and (tmp_path / "out/dump").read_text("utf-8") == "第 1 天"
    with pytest.raises(RuntimeError, match="空文件夹"):
        fetch(bucket, tmp_path / "back")


def test_old_ones_go_too(repo):
    bucket = FakeBucket()
    send(repo.root, bucket)
    repo.prune({"daily": 2, "weekly": 0, "monthly": 0})
    assert send(repo.root, bucket)["removed"] == 2
    assert bucket.files.keys() == {*repo.index(), INDEX}


def test_replacing_the_only_backup_is_fine(tmp_path):
    bucket, repo = FakeBucket(), Repo(tmp_path / "one", b"k" * 32)
    for i in range(2):
        add(repo, tmp_path, i)
        repo.prune({"daily": 1, "weekly": 0, "monthly": 0})
        send(repo.root, bucket)
    assert bucket.files.keys() == {*repo.index(), INDEX}


def test_lost_local_backups_do_not_wipe_the_copy(repo, tmp_path):
    bucket = FakeBucket()
    for i in (3, 4):
        add(repo, tmp_path, i)
    send(repo.root, bucket)
    fresh = Repo(tmp_path / "new", b"k" * 32)
    with pytest.raises(RuntimeError, match="还没有备份"):
        send(fresh.root, bucket)
    add(fresh, tmp_path, 7)
    with pytest.raises(RuntimeError, match="没有删"):
        send(fresh.root, bucket)
    assert "snapshots/20260101-040000.snap" in bucket.files


def test_broken_file_is_not_sent(repo):
    name = next(n for n in repo.index() if n.startswith("objects/"))
    (repo.root / name).write_bytes(b"x" * 50)
    with pytest.raises(RuntimeError, match="坏了"):
        send(repo.root, FakeBucket())


def test_names_cannot_escape(tmp_path):
    bucket = FakeBucket()
    bucket.files["../evil"] = b""
    with pytest.raises(RuntimeError):
        fetch(bucket, tmp_path / "in")


def test_nothing_there_is_an_error(tmp_path):
    with pytest.raises(RuntimeError, match="一份备份都没有"):
        fetch(FakeBucket(), tmp_path / "back")
