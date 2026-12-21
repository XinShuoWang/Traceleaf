"""Bare Git transport for a collection of opaque keys. One commit per swap."""

import re
import subprocess
import tempfile
from pathlib import Path

from .base import Batch, Conflict, Missing, OutcomeUnknown, Rejected, StoreError, Unchanged, Value

REF = "refs/heads/main"


def checked(key):
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(/[A-Za-z0-9_][A-Za-z0-9_.-]*)*", key):
        raise StoreError("非法存储路径")
    return key.encode("ascii")


class GitStore:
    def __init__(self, git, env, root, remote):
        self.cwd = root
        self.env = dict(env, LC_ALL="C")
        self.cmd = [
            str(git),
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "commit.gpgSign=false",
            "-c",
            "gc.auto=0",
        ]
        self.revision = None
        self.tree = {}
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not (root / "HEAD").exists():
            self.run("init", "--bare", "-b", "main", ".")
            self.run("remote", "add", "origin", remote)
        if self.run("config", "--get", "remote.origin.url").decode().strip() != remote:
            raise StoreError("本地缓存已绑定其他 Git 仓库")
        for field in ("AUTHOR", "COMMITTER"):
            self.env["GIT_" + field + "_NAME"] = "Traceleaf"
            self.env["GIT_" + field + "_EMAIL"] = "traceleaf@localhost.invalid"

    def run(self, *args, stdin=b"", env=None):
        try:
            return subprocess.run(
                [*self.cmd, *args],
                input=stdin,
                cwd=self.cwd,
                env=env or self.env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=300,
                check=True,
            ).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            error = OutcomeUnknown if args[0] == "push" else StoreError
            raise error(f"Git {args[0]} 失败，请检查连接、仓库权限和本地缓存") from exc

    def head(self):
        refs = self.run("ls-remote", "--refs", "origin")
        if not refs:
            return None
        for line in refs.splitlines():
            if line.endswith(b"\t" + REF.encode()):
                return line.split()[0].decode()
        raise StoreError("请使用空仓库或 main 分支")

    def is_empty(self):
        return self.head() is None

    def _load(self, head):
        if head == self.revision:
            return
        self.run("fetch", "--quiet", "--no-tags", "origin", REF)
        rev = self.run("rev-parse", "FETCH_HEAD^{commit}").strip().decode()
        tree = {}
        for entry in self.run("ls-tree", "-r", "-z", rev).split(b"\0"):
            if not entry:
                continue
            meta, name = entry.split(b"\t", 1)
            mode, kind, oid = meta.split()
            key = name.decode("ascii", "replace")
            if mode != b"100644" or kind != b"blob" or checked(key) != name or key in tree:
                raise StoreError("Git 对象类型或路径异常")
            tree[key] = oid
        self.run("update-ref", REF, rev)
        self.revision, self.tree = rev, tree

    def read(self, key, if_changed_since=None):
        checked(key)
        head = self.head()
        if head is None:
            self.revision, self.tree = None, {}
            return Missing()
        if head == if_changed_since:
            return Unchanged()
        self._load(head)
        if key not in self.tree:
            return Missing()
        return Value(self.run("cat-file", "blob", self.tree[key]), self.revision)

    def read_many(self, keys):
        if not self.revision:
            self._load(self.head())
        try:
            items = [(k, self.tree[k]) for k in keys]
        except KeyError as exc:
            raise StoreError("快照引用的 Git 对象不存在") from exc
        with tempfile.TemporaryFile(dir=self.cwd) as ids:
            for _, oid in items:
                ids.write(oid + b"\n")
            ids.seek(0)
            with subprocess.Popen(
                [*self.cmd, "cat-file", "--batch"],
                stdin=ids,
                stdout=subprocess.PIPE,
                env=self.env,
                cwd=self.cwd,
            ) as proc:
                try:
                    for key, oid in items:
                        hdr = proc.stdout.readline().split()
                        if len(hdr) != 3 or hdr[:2] != [oid, b"blob"]:
                            raise StoreError("Git 对象不完整")
                        size = int(hdr[2])
                        data = proc.stdout.read(size)
                        if len(data) != size or proc.stdout.read(1) != b"\n":
                            raise StoreError("Git 对象读取失败")
                        yield key, data
                    if proc.wait() != 0:
                        raise StoreError("Git cat-file 失败")
                finally:
                    if proc.poll() is None:
                        proc.kill()

    def batch(self):
        return GitBatch(self)


class GitBatch(Batch):
    def __init__(self, store):
        super().__init__(store)
        self.staged = {}

    def _hash(self, data):
        return self.store.run("hash-object", "-w", "--stdin", "--no-filters", stdin=data).strip()

    def put(self, key, data):
        checked(key)
        oid = self._hash(data)
        if self.staged.setdefault(key, oid) != oid:
            raise StoreError("不可变对象内容冲突")

    def swap(self, key, expected, data):
        checked(key)
        git = self.store
        base = None if isinstance(expected, Missing) else expected
        if git.head() != base:
            raise Conflict("Git 分支已变化")
        if base:
            git._load(base)
            if git.revision != base:
                raise Conflict("Git 拉取期间分支已变化")
            for name, oid in self.staged.items():
                if git.tree.get(name, oid) != oid:
                    raise StoreError("不可变对象内容冲突")
        self.staged[key] = self._hash(data)
        with tempfile.TemporaryDirectory(dir=git.cwd) as tmp:
            env = dict(git.env, GIT_INDEX_FILE=str(Path(tmp) / "index"))
            git.run("read-tree", base or "--empty", env=env)
            records = b"".join(
                b"100644 " + oid + b"\t" + checked(k) + b"\0" for k, oid in self.staged.items()
            )
            git.run("update-index", "-z", "--index-info", env=env, stdin=records)
            tree = git.run("write-tree", env=env).strip()
        # The advertised tip must still match, even if someone rewound the branch.
        parent = ["-p", base] if base else []
        rev = (
            git.run("commit-tree", tree, *parent, "-m", "Sync encrypted archive").strip().decode()
        )
        try:
            git.run(
                "push",
                "--porcelain",
                f"--force-with-lease={REF}:{base or ''}",
                "origin",
                rev + ":" + REF,
            )
        except OutcomeUnknown as exc:
            actual = git.head()
            if actual != rev:
                if actual != base:
                    raise Conflict("Git 分支已变化") from None
                # A negative server acknowledgement is distinct from a lost reply.
                output = getattr(exc.__cause__, "stdout", None) or b""
                if any(
                    line.startswith(b"!\t") and b"\t[remote rejected]" in line
                    for line in output.splitlines()
                ):
                    raise Rejected("远端拒绝更新，请检查写入权限和分支规则") from None
                raise
        git.tree = {**(git.tree if base else {}), **self.staged}
        git.revision = rev
        return rev
