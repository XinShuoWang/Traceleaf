import os
import sys
from pathlib import Path

from app.wiring import build, search_backend
from archive.validation import safe
from bootstrap import init
from commands.wecom import contact, migrate
from config import keygen
from context import Context
from core import watcher
from search.cli import query


def main(args):
    op, *rest = args
    # Stop and status must work even if config.json has become unreadable.
    if op == "watch":
        watch_opts = watcher.options(rest)
    ctx = Context.create(Path.cwd(), os.environ["TL_PLATFORM"])
    if op == "keygen":
        with ctx.lock():
            keygen(ctx.paths.config)
        return
    if op == "init":
        with ctx.lock():
            init(ctx)
        return
    if not ctx.paths.ready.exists():
        raise ValueError("请先运行 ./traceleaf init")
    for p in (ctx.paths.local, ctx.paths.state, ctx.paths.shared):
        safe(p).mkdir(parents=True, exist_ok=True)
    backend = search_backend(ctx)
    app = build(ctx, indexer=backend.index)
    if op == "compress":
        if rest in (["--help"], ["-h"]):
            print("compress 默认预览当前快照。--apply 仅压缩远端记录。")
            return
        if rest not in ([], ["--apply"], ["--dry-run"]):
            raise ValueError(f"用法 ./traceleaf {op} [--dry-run | --apply]")
        with ctx.lock():
            engine = app.engine()
            engine.compress(apply=rest == ["--apply"])
    elif op == "contact":
        contact(ctx, app, rest)
    elif op == "migrate-wecom":
        if rest:
            raise ValueError("用法 ./traceleaf migrate-wecom")
        migrate(ctx, app)
    elif op in ("collect", "sync", "index", "run"):
        if rest and (op not in ("sync", "run") or rest != ["--full"]):
            raise ValueError("用法 ./traceleaf sync [--full] 或 run [--full]")
        app.job(op, full=bool(rest))
    elif op == "watch":
        watcher.start(watch_opts)
    elif op == "status":
        print(
            "Traceleaf 0.14.0",
            ctx.platform,
            "主机",
            ctx.config.machine,
            "存储",
            ctx.config.storage.kind if ctx.config.storage else "本地",
            "配置密钥",
            bool(ctx.config.key),
            "检测到的来源",
            app.registry.detected(
                lambda name, exc: print("探测失败", name, exc, file=sys.stderr)
            ),
            flush=True,
        )
        print("笔记目录", ctx.paths.documents)
        backend.status()
    elif op in ("search", "query", "vsearch", "lookup"):
        query(backend, app.registry, ctx.config.machine, ctx.config.max_results, op, rest)
    elif op == "read":
        backend.read(*rest)
    elif op == "embed":
        backend.embed(*rest)
    elif op == "qmd":
        backend.raw(*rest)
    elif op == "mcp":
        backend.mcp()
    elif op == "lark":
        from commands.lark import lark

        lark(ctx, rest)
    elif op == "wecom":
        ctx.run([ctx.paths.node, ctx.paths.wecom, *rest])
    elif op == "git":
        if not ctx.paths.git.exists():
            from storage.providers import _install_git
            _install_git(ctx)
        ctx.run([ctx.paths.git, *rest], env=ctx.git_env)
    else:
        raise ValueError("未知命令，请用 ./traceleaf help")
