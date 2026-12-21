"""Git transport must satisfy the same conditional byte operations as other stores."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from store_contract import StoreContract, Missing, StoreError
from extensions import GitFixture
from storage.git import GitStore


class GitTests(StoreContract, GitFixture):
    def clients(self):
        return tuple(
            GitStore(ctx.paths.git, ctx.git_env, ctx.paths.work, str(self.remote))
            for ctx in (self.a, self.b)
        )

    def test_one_commit_per_batch(self):
        a, b = self.clients()
        t = a.batch().replace_if("current", Missing(), b"zero")
        batch = b.batch()
        batch.put_immutable("objects/one", b"one")
        batch.put_immutable("objects/two", b"two")
        n = batch.replace_if("current", t, b"next")
        self.assertEqual(a.read("current").token, n)
        self.assertEqual(a.run("rev-parse", n + "^").strip().decode(), t)

    def test_explicit_rejection_is_definitive(self):
        from storage.base import Rejected

        a, _ = self.clients()
        old = a.batch().replace_if("current", Missing(), b"ok")
        hook = self.remote / "hooks/pre-receive"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o700)
        with self.assertRaises(Rejected):
            a.batch().replace_if("current", old, b"refused")
        self.assertEqual(a.read("current").token, old)

    def test_reject_unsafe_paths(self):
        a, _ = self.clients()
        for key in ("../page", "/abs", "a//b", "a\nb", ".git/config", "-opts"):
            with self.subTest(key=key), self.assertRaises(StoreError):
                a.batch().put_immutable(key, b"bad")


if __name__ == "__main__":
    unittest.main()
