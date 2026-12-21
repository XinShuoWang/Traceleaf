"""Authenticate a stable snapshot before collection. Only archive advances applied."""

import tempfile
import time
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

from storage.base import Conflict, OutcomeUnknown, Rejected
from storage.current import Current
from storage.layout import Incoming, Updates
from storage.manifest import Manifest

from .recovery import Pending
from .repack import Repack


@dataclass
class Revision:
    cache: Manifest
    current: Current | None
    delta: bool
    records: list
    catalogs: dict
    updates: Updates


class SyncEngine:
    def __init__(self, snapshot, vault, repository):
        self.snapshot = snapshot
        self.vault, self.repository = vault, repository
        self.catalogs = snapshot.rules.catalogs
        self.pending = Pending(snapshot, vault, repository)

    def _begin(self, full, create):
        self.snapshot.changes.reset()
        cache = Manifest(self.snapshot, self.vault)
        if not full:
            cache.load()
        current = self.repository.load(cache.current, create=create)
        delta = cache.current is not None
        deleted = {}
        records = []
        if current:
            diff = self.repository.changes(cache.current, current)
            if delta and diff.removed:
                for namespace, catalog in self.catalogs.items():
                    for key in cache.catalogs[namespace]:
                        raw = catalog.record_path(key)
                        for hour in cache.parts.get(raw.decode(), {}):
                            deleted[self.vault.name(raw, hour)] = (namespace, key)
                if diff.removed - deleted.keys():
                    delta = False
                    diff = self.repository.changes(None, current)
            records = list(diff.changed.items())
        catalogs = deepcopy(cache.catalogs) if delta else {n: {} for n in self.catalogs}
        draft = self.repository.begin(current) if current else None
        updates = Updates(self.vault, draft, self.snapshot.rules, cache.parts if delta else {})
        if delta:
            for name in diff.removed:
                namespace, key = deleted[name]
                catalogs[namespace].pop(key, None)
                updates.parts.pop(self.catalogs[namespace].record_path(key).decode(), None)
        return Revision(cache, current, delta, records, catalogs, updates)

    def _read(self, tx, folder=None, repack=None):
        incoming = Incoming(self.snapshot.rules, folder)
        for name, ct in self.repository.blobs(tx.records):
            payload, plain = self.vault.open_record(name, ct)
            raw, body = self.vault.decode(name, plain)
            path = raw.decode()
            hour = tx.updates.observe(name, path, body)
            namespace = path.partition("/")[0]
            if namespace in self.catalogs:
                key, value = self.catalogs[namespace].decode(raw, body)
                tx.catalogs[namespace][key] = value
            elif self.snapshot.validate(path, body, incoming=True):
                incoming.accept(name, path, hour, body)
            if repack is not None:
                repack.record(tx.updates, name, ct, payload, plain)
        incoming.finish()

    def _publish(self, tx, kind, intent=None):
        if tx.updates.objects:
            op = self.pending.prepare(tx.current, kind, intent)
            try:
                tx.current = tx.updates.store.publish(tx.updates.objects, op)
            except Rejected:
                self.pending.clear()
                raise

    def _retry(self, full, operation, *, kind=None, create=False):
        for attempt in range(4):
            recovering = self.pending.path.exists()
            if (
                recovering
                and kind
                and kind != "archive"
                and self.pending.read()["kind"] == "archive"
            ):
                raise ValueError("请先执行 sync 确认上次归档写入")
            try:
                tx = self._begin(full or recovering, create and not recovering)
                return operation(tx, recovering and kind is not None)
            except (Conflict, OutcomeUnknown):
                if attempt == 3:
                    raise
                time.sleep(attempt + 1)

    def edit_catalog(self, name, edit):
        catalog = self.catalogs[name]

        def apply(tx, recovering):
            self._read(tx)
            already_done = False
            if recovering:
                prior = self.pending.read()
                if prior["kind"] == name and hasattr(edit, "resume"):
                    edit.resume(prior["intent"])
                accepted = self.pending.recover(tx.current)
                already_done = (
                    accepted
                    and accepted["kind"] == name
                    and accepted["intent"]
                    and accepted["intent"] == getattr(edit, "intent", None)
                )
            items = tx.catalogs[name]
            if edit is not None and not already_done:
                catalog.apply(items, edit, tx.updates)
                self._publish(tx, name, getattr(edit, "intent", None))
            catalog.save(items)
            if edit is not None:
                self.pending.clear()
            return items

        return self._retry(
            False, apply, kind=name if edit is not None else None, create=edit is not None
        )

    def compress(self, apply):
        def convert(tx, recovering):
            if tx.current is None:
                print("远端暂无 Traceleaf 记录，无需压缩")
                return
            stats = Repack(False)
            self._read(tx, repack=stats)
            if recovering:
                self.pending.recover(tx.current)
            stats.report(len(tx.records))
            if not apply or not stats.changed:
                print("没有修改远端归档")
                return
            # Do not stage anything before every input has authenticated.
            self._read(tx, repack=Repack(True))
            self._publish(tx, "compress")
            self.pending.clear()
            print(f"压缩完成，当前快照减少 {stats.before - stats.after:,} 字节。")

        return self._retry(True, convert, kind="compress" if apply else None)

    def archive(self, *, full=False, collect=None):
        snapshot = self.snapshot

        def attempt(tx, recovering):
            nonlocal collect
            with tempfile.TemporaryDirectory(dir=snapshot.shared.parent) as tmp:
                self._read(tx, folder=Path(tmp))
                if recovering:
                    self.pending.recover(tx.current)
                snapshot.restore(Path(tmp), tx.catalogs, tx.cache if tx.delta else None)
                if collect is not None:
                    collect(tx.catalogs)
                    collect = None
                snapshot.stage(tx.updates)
                self._publish(tx, "archive")
                try:
                    for name, catalog in self.catalogs.items():
                        catalog.save(tx.catalogs[name])
                    snapshot.finish()
                    tx.cache.save(tx.current, tx.catalogs, tx.updates.parts)
                    self.pending.clear()
                except Exception as exc:
                    raise ValueError(f"远端已确认，本地收尾未完成，请重试同步。{exc}") from exc
                print(
                    f"同步 {'增量' if tx.delta else '全量'} · 解密 {len(tx.records)} 条 · 本地读取 {snapshot.reads} 条 · 加密 {snapshot.sealed} 条"
                )

        return self._retry(full, attempt, kind="archive", create=True)
