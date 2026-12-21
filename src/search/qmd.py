"""QMD process, index markers and read-only access to indexed snapshots."""

import hashlib
import json
import os
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs

from archive.scope import collections
from utils.filesystem import write

from .service import Candidate


def index_token(changes, embed):
    paths = changes.paths
    digest = hashlib.sha256()
    digest.update(str((str(paths.local), str(paths.shared), embed)).encode())
    for path, stamp in changes.inventory().items():
        digest.update(os.fsencode(path) + b"\0" + str(stamp).encode() + b"\0")
    return digest.hexdigest()


def index_marker(token, db):
    # The database may have been created during indexing. Keep the original
    # input token so a concurrent edit is picked up by the next invocation.
    info = db.stat()
    return f"{token}:{info.st_dev}:{info.st_ino}".encode()


def qconfig(ctx):
    cfg = {"collections": collections(ctx.paths)}
    target = Path(ctx.env["QMD_CONFIG_DIR"]) / "index.yml"
    marker = ctx.paths.data / "state/qmd-settings"
    settings = json.dumps(cfg, ensure_ascii=False, indent=2).encode()
    if (
        not target.exists()
        or target.read_bytes() != settings
        or not marker.exists()
        or marker.read_bytes() != settings
    ):
        write(target, settings)
        write(marker, settings)


def command_args(ctx, *args):
    # Pin QMD to this installation even when an ancestor contains .qmd/index.yml.
    for arg in args:
        if arg.split("=", 1)[0] in ("--index", "--config") or (
            arg.startswith("qmd://") and "index" in parse_qs(arg.partition("?")[2])
        ):
            raise ValueError("请使用 Traceleaf 管理的索引")
    qconfig(ctx)
    return [ctx.paths.node, ctx.paths.qmd, "--index", "index", *args]


def qmd(ctx, *args):
    ctx.run(command_args(ctx, *args), cwd=ctx.paths.private)


def index(ctx, changes, force=False):
    embed = ctx.config.auto_embed
    db = ctx.paths.cache / "qmd/index.sqlite"
    marker = ctx.paths.data / "progress" / "qmd-input"
    cfg = Path(ctx.env["QMD_CONFIG_DIR"]) / "index.yml"
    token = index_token(changes, embed)
    if (
        not force
        and db.is_file()
        and db.stat().st_size
        and cfg.is_file()
        and marker.exists()
        and marker.read_bytes() == index_marker(token, db)
    ):
        print("检索内容未变，跳过 QMD")
        return
    marker.unlink(missing_ok=True)
    qmd(ctx, "update")
    if embed:
        qmd(ctx, "embed")
    # Failed indexing leaves no marker, so even a quiet sync retries QMD.
    if db.is_file():
        write(marker, index_marker(token, db))


def _candidate(db, row):
    # Never interpret a result URI as a filesystem path. A newer version of the
    # same document must not supply metadata for an older result.
    collection, _, path = row["file"].removeprefix("qmd://").partition("/")
    record = db.execute(
        "SELECT c.doc FROM documents d JOIN content c ON d.hash=c.hash "
        "WHERE d.collection=? AND d.path=? AND d.active=1 AND substr(d.hash,1,6)=?",
        (collection, path, row["docid"].lstrip("#")),
    ).fetchone()
    return Candidate(row, collection, path, record[0] if record else None)


class QmdBackend:
    def __init__(self, ctx):
        self.ctx = ctx

    def index(self, changes, force=False):
        index(self.ctx, changes, force)

    def status(self):
        qmd(self.ctx, "status")

    def read(self, *args):
        qmd(self.ctx, "get", *args)

    def embed(self, *args):
        qmd(self.ctx, "embed", *args)

    def raw(self, *args):
        if not args or args[0] not in {
            "status",
            "ls",
            "search",
            "vsearch",
            "query",
            "get",
            "multi-get",
            "--version",
            "--help",
            "-h",
        }:
            raise ValueError("仅允许查询受管索引")
        qmd(self.ctx, *args)

    def mcp(self):
        ctx = self.ctx
        args = command_args(ctx, "mcp")
        os.chdir(ctx.paths.private)
        os.execve(ctx.paths.node, list(map(str, args)), ctx.env)

    def candidates(self, op, text, limit):
        ctx = self.ctx
        opts = ["--all"] if limit is None else ["-n", str(limit)]
        command = ["search", text]
        if op in ("query", "vsearch"):
            spec = "vec: " + text
            if op == "query":
                spec = "lex: " + text + "\n" + spec
            command = ["query", spec, "--no-rerank"]
        raw = ctx.run(
            command_args(ctx, *command, "--json", *opts),
            cwd=ctx.paths.private,
            stdout=subprocess.PIPE,
        )
        rows = json.loads(raw.stdout)
        if rows:
            uri = (ctx.paths.cache / "qmd/index.sqlite").as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True)) as db:
                for row in rows:
                    yield _candidate(db, row)
