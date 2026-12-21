"""Shared test database; hooks simulate delayed I/O and lost replies."""

from uuid import uuid4
from threading import Lock

_swap_lock = Lock()
from storage.base import Batch, Conflict, Missing, StoreError, Unchanged, Value


class MemoryStore:
    def __init__(self, db=None):
        self.db = db if db is not None else {}
        self.reads = []
        self.before = self.after = None

    def read(self, key, if_changed_since=None):
        value = self.db.get(key)
        if value is None:
            return Missing()
        return Unchanged() if if_changed_since == value.token else value

    def read_many(self, keys):
        for key in keys:
            self.reads.append(key)
            if key not in self.db:
                raise StoreError("missing")
            yield key, self.db[key].data

    def is_empty(self):
        return not self.db

    def batch(self):
        return MemoryBatch(self)


class MemoryBatch(Batch):
    def put(self, key, data):
        if self.store.db.setdefault(key, Value(data, uuid4().hex)).data != data:
            raise StoreError("collision")

    def swap(self, key, expected, data):
        store = self.store
        if store.before:
            store.before(key, expected, data)
        with _swap_lock:
            old = store.db.get(key)
            if (old is None) != isinstance(expected, Missing) or (old and expected != old.token):
                raise Conflict()
            value = Value(data, uuid4().hex)
            store.db[key] = value
        if store.after:
            store.after()
        return value.token
