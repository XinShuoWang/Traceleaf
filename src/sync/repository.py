"""Publish an authenticated snapshot via one conditional operation on opaque bytes."""

from dataclasses import dataclass, replace
from uuid import uuid4

from storage.base import Conflict, Missing, ObjectStore, StoreError, Unchanged
from storage.current import Current
from storage.layout import digest
from utils.filesystem import encode

KEY = "current"


def object_key(oid):
    return f"objects/{oid[:2]}/{oid}"


@dataclass
class Delta:
    changed: dict[bytes, str]
    removed: set[bytes]


class SnapshotRepository:
    def __init__(self, store: ObjectStore, vault, binding):
        self.store, self.vault, self.binding = store, vault, binding

    def load(self, cache, *, create):
        if cache and cache.archive != self.binding.archive:
            raise ValueError("本地清单与归档不匹配")
        value = self.store.read(KEY, cache.token if cache else None)
        if isinstance(value, Unchanged):
            if cache is None:
                raise StoreError("后端未返回完整清单")
            return cache
        if isinstance(value, Missing):
            if self.binding.archive:
                raise ValueError("已绑定的远端清单丢失")
            if self.store.is_empty():
                if not create:
                    return None
                try:
                    fresh = self._swap(self.store.batch(), Missing(), Current.empty())
                except Conflict:
                    pass  # concurrent initialization, authenticate the winner below
                else:
                    self.binding.check(fresh.archive)
                    return fresh
            value = self.store.read(KEY)
            if isinstance(value, Missing):
                raise ValueError("需要空存储目标或有效的归档清单")
        current = Current.open(value, self.vault)
        self.binding.check(current.archive)
        return current

    def _swap(self, batch, expected, candidate):
        encrypted = self.vault.seal_inventory(encode(candidate.payload()))
        token = batch.replace_if(KEY, expected, encrypted)
        return replace(candidate, token=token)

    def invalidate(self, current):
        # Fence a delayed request without changing any records or receipts.
        return self._swap(self.store.batch(), current.token, replace(current, nonce=uuid4().hex))

    @staticmethod
    def changes(previous, current):
        if not previous:
            return Delta(current.entries, set())
        if previous.token == current.token:
            return Delta({}, set())
        old = previous.entries
        return Delta(
            {k: v for k, v in current.entries.items() if old.get(k) != v},
            old.keys() - current.entries.keys(),
        )

    def blobs(self, items):
        pending = {}
        for name, oid in items:
            pending.setdefault(object_key(oid), []).append(name)
        if not pending:
            return
        for key, data in self.store.read_many(list(pending)):
            if key not in pending or object_key(digest(data)) != key:
                raise ValueError("密文对象摘要不匹配")
            for name in pending.pop(key):
                yield name, data
        if pending:
            raise StoreError("快照引用的密文对象缺失")

    def begin(self, current):
        return Draft(self, current)


class Draft:
    def __init__(self, repo, current):
        self.repo, self.current = repo, current
        self.batch = repo.store.batch()

    def put(self, ciphertext):
        oid = digest(ciphertext)
        self.batch.put_immutable(object_key(oid), ciphertext)
        return oid

    def publish(self, changes, operation_id):
        entries = self.current.entries.copy()
        for name, oid in changes.items():
            if oid is None:
                entries.pop(name, None)
            else:
                entries[name] = oid
        if entries == self.current.entries:
            return self.current
        receipts = {**self.current.receipts, self.repo.binding.writer: operation_id}
        candidate = replace(self.current, nonce=uuid4().hex, entries=entries, receipts=receipts)
        return self.repo._swap(self.batch, self.current.token, candidate)
