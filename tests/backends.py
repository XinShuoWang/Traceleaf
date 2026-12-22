"""Adding a backend requires a factory and a parser, never a sync-engine branch."""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extensions import GitFixture, build, write
from context import Context
from config import Config
from memory_store import MemoryStore
from storage.base import OutcomeUnknown, Conflict
from storage.providers import PROVIDERS, Target
from s3_store import FakeS3
from commands.wecom import contact


class ProviderTests(GitFixture):
    def setUp(self):
        super().setUp()
        self.store = MemoryStore()

        def memory(settings):
            return Target("memory", settings["name"], lambda ctx: self.store)

        self.enterContext(patch.dict(PROVIDERS, memory=memory))
        self.cfg = dict(type="memory", name="private")

    def app(self, host, settings=None):
        write(
            host.paths.config,
            json.dumps(
                dict(
                    machine=host.config.machine,
                    key=self.key,
                    storage=settings or self.cfg,
                    auto_embed=False,
                )
            ).encode(),
        )
        ctx = Context.create(host.paths.root, "test")
        return build(ctx, indexer=self.index)

    def test_extensible_and_lazy(self):
        a, b = self.app(self.a), self.app(self.b)
        page = self.a.paths.local / "documents/page.md"
        write(page, b"first")
        a.job("index")
        self.assertFalse(self.store.db)
        a.job("sync")
        b.job("sync")
        self.assertEqual((self.b.paths.shared / "alpha/documents/page.md").read_bytes(), b"first")
        self.assertFalse(self.a.paths.work.exists())
        self.assertEqual(self.app(self.a).ctx.paths.book.name, "contacts.json")

    def test_reject_mixed_and_legacy(self):
        for data in (
            {"repo": "legacy"},
            {"storage": self.cfg, "repo": "legacy"},
            {"storage": {"type": "other"}},
            {"storage": {"type": "git", "url": "test", "bucket": "test"}},
        ):
            write(self.a.paths.config, json.dumps(data).encode())
            with self.assertRaises(ValueError):
                Config.load(self.a.paths.config)

    def test_missing_config_explains_recovery(self):
        path = self.a.paths.config
        path.unlink()
        with self.assertRaisesRegex(ValueError, "config.json.*恢复"):
            Config.load(path)
        self.assertFalse(path.exists())

    def test_config_loader_leaves_directories_untouched(self):
        path = self.a.paths.config
        path.unlink()
        path.mkdir(mode=0o700)
        before = path.stat().st_mode
        with self.assertRaises(ValueError):
            Config.load(path)
        self.assertEqual(path.stat().st_mode, before)

    def test_lost_response_and_second_writer(self):
        a, b = self.app(self.a), self.app(self.b)
        a.job("sync")

        def interrupt():
            self.store.after = None
            write(self.b.paths.local / "documents/b.md", b"other")
            b.job("sync")
            raise OutcomeUnknown()

        collect = Mock()
        write(self.a.paths.local / "documents/a.md", b"first")
        self.store.after = interrupt
        with patch("sync.engine.time.sleep"):
            a.engine().archive(collect=collect)
        self.assertEqual(collect.call_count, 1)
        self.assertEqual((self.a.paths.shared / "beta/documents/b.md").read_bytes(), b"other")
        self.assertFalse((self.a.paths.data / "progress/pending.v2").exists())

    def test_retry_budget(self):
        a = self.app(self.a)
        a.job("sync")
        write(self.a.paths.local / "documents/a.md", b"unpublished")
        collect = Mock()
        self.store.before = Mock(side_effect=Conflict("lost"))
        with patch("sync.engine.time.sleep"), self.assertRaises(Conflict):
            a.engine().archive(collect=collect)
        self.assertEqual(self.store.before.call_count, 4)
        self.assertEqual(collect.call_count, 1)

    def test_named_remove_only_removes_the_selected_generation(self):
        from sources.wecom.contacts import command

        old = dict(name="Alice", userid="wo1", generation="a" * 32)
        book = {"wo1": dict(old, generation="b" * 32)}

        def transact(edit):
            if edit is None:
                return {"wo1": old}
            edit(book)

        command(["remove", "Alice"], None, transact)
        self.assertEqual(book["wo1"]["generation"], "b" * 32)

    def test_removed_generation_is_not_replayed(self):
        a, b = self.app(self.a), self.app(self.b)
        args = ["--id", "test"]
        contact(a.ctx, a, ["add", *args])

        def interrupt():
            self.store.after = None
            contact(b.ctx, b, ["add", *args])
            raise OutcomeUnknown()

        self.store.after = interrupt
        with patch("sync.engine.time.sleep"):
            contact(a.ctx, a, ["remove", *args])
        contact(b.ctx, b, ["list"])
        self.assertIn("test", json.loads(b.ctx.paths.book.read_bytes()))

    def test_s3_without_git(self):
        cfg = dict(type="s3", bucket="test-bucket", prefix="notes/", region="us-east-1")
        s3 = FakeS3()
        with (
            patch("boto3.Session") as session,
            patch("storage.git.GitStore", side_effect=AssertionError),
        ):
            session.return_value.client.return_value = s3
            a, b = self.app(self.a, cfg), self.app(self.b, cfg)
            write(a.ctx.paths.local / "documents/page.md", b"S3Probe")
            a.job("sync")
            b.job("sync")
            self.assertEqual(
                (b.ctx.paths.shared / "alpha/documents/page.md").read_bytes(), b"S3Probe"
            )
            self.assertFalse(a.ctx.paths.work.exists())
            self.assertEqual(s3.lists, 1)
            self.assertFalse(any(b"S3Probe" in body for body, _ in s3.db.values()))


if __name__ == "__main__":
    unittest.main()
