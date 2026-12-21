"""Compose the CLI once per invocation. Local actions never initialize a repository."""

from archive.records import MachinePages
from core.pipeline import Pipeline
from search import provenance
from search.qmd import QmdBackend
from sources.agent import NATIVE, AgentPages, AgentSource, exporter
from sources.base import SourceSpec
from sources.lark.client import Client as LarkClient
from sources.lark.collector import LarkSource
from sources.lark.provenance import chat as lark_chat
from sources.lark.records import LarkRecords
from sources.registry import Registry
from sources.wecom.collector import WeComSource, client
from sources.wecom.provenance import chat
from sources.wecom.records import WeComRecords
from storage.snapshot import Snapshot


def builtins(ctx, api=None):
    # Format-only registrations still resolve historical pages on a new host.
    yield SourceSpec("documents", None, MachinePages("documents"), provenance.document)
    yield SourceSpec("sessions", None, MachinePages("sessions"), provenance.session)
    export = exporter(ctx)
    for name in NATIVE:
        yield SourceSpec(
            name, AgentSource(name, ctx.home, export), AgentPages(name), provenance.session
        )
    yield SourceSpec(
        "wecom", WeComSource(api if api is not None else client(ctx)),
        WeComRecords(ctx.paths.book), chat,
    )
    yield SourceSpec("lark", LarkSource(LarkClient(ctx)), LarkRecords(), lark_chat)


def search_backend(ctx):
    return QmdBackend(ctx)


def build(ctx, registry=None, indexer=None):
    if registry is None:
        registry = Registry(builtins(ctx))

    ctx.paths.page_roots = {"documents", "sessions"} | {
        s.records.folder.split("/")[0] for s in registry.specs.values()
        if not s.records.folder.startswith("@")
    }
    ctx.paths.shared_roots = set(registry.rules.shared)

    def engine(changes):
        from storage.crypto import Vault
        from sync.binding import Binding
        from sync.engine import SyncEngine
        from sync.repository import SnapshotRepository

        target = ctx.config.storage
        if not target:
            raise ValueError("请先配置 storage 和同步密钥")
        snap = Snapshot(ctx.config.machine, ctx.paths, registry.rules, changes)
        vault = Vault(ctx.config.key)
        binding = Binding(snap.progress, [target.kind, target.identity], vault)
        repo = SnapshotRepository(target.connect(ctx), vault, binding)
        return SyncEngine(snap, vault, repo)

    if indexer is None:
        indexer = search_backend(ctx).index
    return Pipeline(ctx, registry, indexer, engine)
