"""Current snapshots do not depend on a Git graph or any SDK."""

import base64
import os
import sys
import tempfile
import unittest
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / p) for p in ("src", "tests", "tools/pylib")]

from memory_store import MemoryStore
from storage.base import StoreError, Value
from storage.crypto import Vault
from sync.binding import Binding
from sync.repository import SnapshotRepository, object_key


class RepositoryTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.vault = Vault(base64.urlsafe_b64encode(os.urandom(32)).decode())
        self.store = MemoryStore()
        self.a = self.repo("left")
        self.b = self.repo("right")

    def repo(self, name, identity="memory"):
        return SnapshotRepository(
            self.store, self.vault, Binding(self.root / name, identity, self.vault)
        )

    def test_initialization_race_and_binding(self):
        self.assertIsNone(self.a.load(None, create=False))

        def race(*args):
            self.store.before = None
            self.winner = self.b.load(None, create=True)

        self.store.before = race
        current = self.a.load(None, create=True)
        self.assertEqual(current, self.winner)
        with self.assertRaises(ValueError):
            self.repo("left", "different").load(None, create=True)
        self.store.db.clear()
        with self.assertRaises(ValueError):
            self.a.load(None, create=True)

    def test_one_changed_hour(self):
        start = self.a.load(None, create=True)
        draft = self.a.begin(start)
        names = [self.vault.name(b"m/documents/page.md", f"2026/01/01/{n}") for n in ("01", "02")]
        first = draft.publish(
            {names[0]: draft.put(b"one"), names[1]: draft.put(b"two")}, "1" * 32
        )
        draft = self.b.begin(self.b.load(None, create=False))
        second = draft.publish({names[0]: draft.put(b"three")}, "2" * 32)
        delta = self.a.changes(first, second)
        self.assertEqual(list(self.a.blobs(delta.changed.items())), [(names[0], b"three")])
        self.assertEqual(len(self.store.reads), 1)
        self.assertIs(self.a.load(second, create=False), second)
        self.assertEqual(set(second.receipts.values()), {"1" * 32, "2" * 32})
        self.assertNotIn(b"page.md", self.store.db["current"].data)
        key = object_key(second.entries[names[0]])
        self.store.db[key] = Value(b"bad", "t")
        with self.assertRaises(ValueError):
            list(self.a.blobs(delta.changed.items()))
        del self.store.db[key]
        with self.assertRaises(StoreError):
            list(self.a.blobs(delta.changed.items()))

    def test_unrecognized_or_tampered_target(self):
        self.store.db["foreign"] = Value(b"text", "t")
        with self.assertRaises(ValueError):
            self.a.load(None, create=True)
        self.store.db.clear()
        self.a.load(None, create=True)
        self.store.db["current"] = Value(b"bad", "t")
        with self.assertRaises(ValueError):
            self.b.load(None, create=True)


if __name__ == "__main__":
    unittest.main()
