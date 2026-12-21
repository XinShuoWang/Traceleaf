"""Shared behavioral contract. Supply two independent clients of one empty store."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools/pylib"), str(ROOT / "tests")]
from storage.base import Conflict, Missing, StoreError, Unchanged, Value


class StoreContract:
    def test_concurrent_create_and_replace(self):
        a, b = self.clients()

        def race(client, payload):
            batch = client.batch()
            start.wait(timeout=10)
            try:
                token = batch.replace_if("current", expected, payload)
                return Value(payload, token)
            except Conflict:
                return None

        expected = Missing()
        with ThreadPoolExecutor(max_workers=2) as pool:
            for round_id in (b"new", b"update"):
                start = Barrier(2)
                futures = [
                    pool.submit(race, a, round_id + b"A"),
                    pool.submit(race, b, round_id + b"B"),
                ]
                wins = [value for f in futures if (value := f.result()) is not None]
                self.assertEqual(len(wins), 1)
                self.assertEqual(a.read("current"), wins[0])
                self.assertEqual(b.read("current"), wins[0])
                expected = wins[0].token

    def test_create_update_and_stale_writer(self):
        a, b = self.clients()
        self.assertTrue(a.is_empty())
        self.assertIsInstance(a.read("current"), Missing)
        t = a.batch().replace_if("current", Missing(), b"first")
        self.assertFalse(b.is_empty())
        self.assertEqual(b.read("current"), Value(b"first", t))
        with self.assertRaises(Conflict):
            b.batch().replace_if("current", Missing(), b"lose")
        u = a.batch().replace_if("current", t, b"second")
        self.assertNotEqual(t, u)
        with self.assertRaises(Conflict):
            b.batch().replace_if("current", t, b"lose")
        self.assertEqual(b.read("current", t), Value(b"second", u))
        self.assertIsInstance(b.read("current", u), Unchanged)

    def test_visibility_and_reuse(self):
        a, b = self.clients()
        batch = a.batch()
        batch.put_immutable("objects/a", b"a")
        batch.put_immutable("objects/b", b"b")
        self.assertIsInstance(b.read("current"), Missing)
        token = batch.replace_if("current", Missing(), b"both")
        self.assertEqual(b.read("current").token, token)
        self.assertEqual(
            dict(b.read_many(["objects/a", "objects/b"])), {"objects/a": b"a", "objects/b": b"b"}
        )
        with self.assertRaises(StoreError):
            list(b.read_many(["objects/absent"]))
        retry = b.batch()
        retry.put_immutable("objects/a", b"a")
        retry.replace_if("current", token, b"next")
        with self.assertRaises(StoreError):
            corrupt = b.batch()
            corrupt.put_immutable("objects/a", b"changed")
            corrupt.replace_if("current", b.read("current").token, b"bad")
        self.assertEqual(b.read("current").data, b"next")
        with self.assertRaises(StoreError):
            batch.replace_if("current", token, b"again")


class MemoryTests(StoreContract, unittest.TestCase):
    def clients(self):
        from memory_store import MemoryStore

        db = {}
        return MemoryStore(db), MemoryStore(db)


if __name__ == "__main__":
    unittest.main()
