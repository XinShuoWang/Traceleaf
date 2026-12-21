"""Run sources independently. A failed publish must not prevent local indexing."""

from archive.changes import ChangeSet

from .result import RunResult


def _collect(spec, paths, changes, catalogs):
    if spec.collector.available():
        writer = spec.records.writer(paths, changes, catalogs)
        spec.collector.collect(writer)


class Pipeline:
    def __init__(self, ctx, registry, indexer, make_engine):
        self.ctx = ctx
        self.registry = registry
        self.index = indexer
        self.make_engine = make_engine

    def engine(self, changes=None):
        return self.make_engine(changes or ChangeSet(self.ctx.paths))

    def job(self, op, full=False):
        if op not in ("collect", "run", "sync", "index"):
            raise ValueError("不支持的任务")
        result = RunResult()
        changes = ChangeSet(self.ctx.paths)

        def collect(catalogs=None):
            for spec in self.registry.collectors():
                result.step(spec.name, _collect, spec, self.ctx.paths, changes, catalogs)

        def remote():
            action = collect if op == "run" else None
            self.engine(changes).archive(full=full, collect=action)

        with self.ctx.lock():
            if op == "sync" or (op == "run" and self.ctx.config.storage):
                result.step("sync", remote)
            elif op in ("run", "collect"):
                collect()
            result.step("index", self.index, changes, force=full or op == "index")
        result.check()
