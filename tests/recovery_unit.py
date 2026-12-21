"""Recovery uses the writer's receipt, even after another client has published."""

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import repository
from sync.recovery import Pending
from storage.base import Conflict
from utils.filesystem import encode, write


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        repository.RepositoryTest.setUp(self)
        self.start = self.a.load(None, create=True)
        self.snap = SimpleNamespace(
            base=self.root / "baseline",
            old={"x": "a", "del": "a", "keep": "a"},
            next_base={"x": "b", "keep": "a"},
            machine="test",
            progress=self.root,
            changes=SimpleNamespace(write=write),
        )
        write(self.snap.base, encode(self.snap.old))
        self.pending = Pending(self.snap, self.vault, self.a)
        self.op = self.pending.prepare(self.start, "archive")
        self.name = self.vault.name(b"test/documents/page.md", "2026/12/21/10")

    repo = repository.RepositoryTest.repo

    def send(self, repo, current, body, op):
        draft = repo.begin(current)
        return draft.publish({self.name: draft.put(body)}, op)

    def test_accepted_before_other_writer(self):
        self.assertNotIn(b"keep", self.pending.path.read_bytes())
        self.send(self.a, self.start, b"first", self.op)
        other = self.b.load(None, create=False)
        latest = self.send(self.b, other, b"other", "b" * 32)
        self.assertEqual(self.pending.recover(latest)["id"], self.op)
        self.assertEqual(json.loads(self.snap.base.read_bytes()), self.snap.next_base)
        self.assertFalse(self.pending.path.exists())

    def test_unpublished_candidate_never_advances(self):
        other = self.b.load(None, create=False)
        latest = self.send(self.b, other, b"other", "b" * 32)
        self.assertIsNone(self.pending.recover(latest))
        self.assertEqual(json.loads(self.snap.base.read_bytes()), self.snap.old)

    def test_fence_in_flight(self):
        with self.assertRaises(Conflict):
            self.pending.recover(self.start)
        with self.assertRaises(Conflict):
            self.send(self.a, self.start, b"late", self.op)
        self.assertEqual(json.loads(self.snap.base.read_bytes()), self.snap.old)

    def test_damaged_pending_or_changed_baseline(self):
        current = self.send(self.a, self.start, b"first", self.op)
        write(self.snap.base, encode({"x": "new"}))
        raw = self.pending.path.read_bytes()
        write(self.pending.path, raw + b"!")
        with self.assertRaises(ValueError):
            self.pending.recover(current)
        write(self.pending.path, raw)
        self.pending.recover(current)
        self.assertEqual(json.loads(self.snap.base.read_bytes()), {"x": "new"})


if __name__ == "__main__":
    unittest.main()
