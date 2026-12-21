"""Run with the distribution Python. No user profile or external repository is used."""

import base64
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SOURCE / "src"), str(SOURCE / "tools/pylib")]
from context import Context
from app.wiring import build
from storage.base import Conflict
from archive.changes import ChangeSet
from archive.records import MachinePages
from sources.base import SourceSpec
from sources.registry import Registry
from search.provenance import document
from search import qmd
from utils import filesystem as fs


class RefactorTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        (self.root / "runtime").symlink_to(SOURCE / "runtime")
        (self.root / "tools/node/node_modules").mkdir(parents=True)
        (self.root / "tools/node/node_modules/@tobilu").symlink_to(
            SOURCE / "tools/node/node_modules/@tobilu"
        )
        fake = self.root / "tools/node/node_modules/@wecom/cli/bin/wecom.js"
        fake.parent.mkdir(parents=True)
        fake.write_text('console.log("unauthorized")')
        self.remote = self.root / "test.git"
        config = {
            "storage": {"type":"git", "url":str(self.remote)},
            "machine": "tester",
            "key": base64.urlsafe_b64encode(os.urandom(32)).decode(),
            "auto_embed": False,
        }
        (self.root / "config.json").write_text(json.dumps(config))
        self.enterContext(patch.dict(os.environ, HOME=str(self.root / "profile")))
        self.ctx = Context.create(self.root, "test")
        self.paths = self.ctx.paths
        self.ctx.run(
            [self.paths.git, "init", "-q", "--bare", "-b", "main", self.remote],
            env=self.ctx.git_env,
        )
        self.paths.state.mkdir(parents=True)
        self.paths.shared.mkdir(parents=True)
        self.folder = self.paths.local / "documents"
        self.folder.mkdir(parents=True)
        self.output = io.StringIO()
        self.enterContext(contextlib.redirect_stdout(self.output))

    def test_import_is_pure(self):
        empty = self.root / "empty"
        empty.mkdir()
        code = """import os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
os.environ.pop('TL_PLATFORM',None)
before=dict(os.environ)
import cli,bootstrap,main
assert not list(Path.cwd().iterdir())
assert before==dict(os.environ)"""
        subprocess.run(
            [sys.executable, "-I", "-B", "-c", code, SOURCE / "src"],
            cwd=empty,
            check=True,
        )

    def test_idle_run(self):
        for n in range(200):
            (self.folder / f"{n}.md").write_text(str(n))
        build(self.ctx).job("run")
        self.output.truncate(0)
        self.output.seek(0)
        with patch.object(fs, "stamp", wraps=fs.stamp) as stamps:
            build(self.ctx).job("run")
        pages = [c.args[0] for c in stamps.call_args_list if c.args[0].suffix == ".md"]
        self.assertEqual(len(set(pages)), 200)
        self.assertEqual(len(pages), 200)
        self.assertIn("解密 0 条 · 本地读取 0 条 · 加密 0 条", self.output.getvalue())
        self.assertIn("跳过 QMD", self.output.getvalue())
        self.assertEqual(build(self.ctx).registry.detected(), [])
        (self.folder / "1.md").write_text("external-edit")
        build(self.ctx).job("run")
        self.assertIn("本地读取 1 条 · 加密 1 条", self.output.getvalue())

    def test_external_writer_and_changes(self):
        c = ChangeSet(self.paths)
        p = self.folder / "p.md"
        p.write_text("a")
        before = c.inventory().copy()
        p.write_text("external")
        c.external_changes(self.folder)
        other = self.folder / "new.md"
        c.write(other, b"new")
        c.compare(before)
        self.assertEqual(c.modified, {p})
        self.assertEqual(c.added, {other})
        old = qmd.index_token(c, False)
        p.unlink()
        c.forget(p)
        c.compare(before)
        self.assertEqual(c.removed, {p})
        self.assertNotEqual(old, qmd.index_token(c, False))

    def test_retry_index(self):
        context = self.ctx
        c = ChangeSet(self.paths)
        marker = self.paths.data / "progress/qmd-input"
        (self.folder / "q.md").write_text("recover")
        qmd.index(context, c)
        self.assertTrue(marker.exists())
        with (
            patch.object(qmd, "qmd", side_effect=OSError("unavailable")),
            self.assertRaises(OSError),
        ):
            qmd.index(context, c, force=True)
        self.assertFalse(marker.exists())
        qmd.index(context, c)
        self.assertTrue(marker.exists())

    def test_source_isolation(self):
        class Broken:
            name = "failed"

            def available(self):
                raise ValueError("unavailable")

        class Good:
            name = "good"

            def available(self):
                return True

            def collect(self, job):
                job.write_page("ok.md", b"ok")

        registry = Registry([
            SourceSpec("failed", Broken(), MachinePages("failed"), document),
            SourceSpec("good", Good(), MachinePages("documents"), document),
        ])
        with (
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(ValueError, "failed"),
        ):
            build(self.ctx, registry=registry).job("collect")
        self.assertEqual((self.folder / "ok.md").read_bytes(), b"ok")

    def test_migration_and_retry(self):
        rel = Path("direct") / ("a" * 32) / "2026-12-10.md"
        legacy = self.paths.local / "wecom" / rel
        fs.write(legacy, b"# daily\n\n## 09:00:00 \xc2\xb7 name\n\n> hello\n\n")
        app = build(self.ctx)
        engine = app.engine()
        engine.archive()
        account = "f" * 64
        calls = []

        def migrate(catalogs):
            calls.append(True)
            app.registry.specs["wecom"].records.migration_target = account

        publish = engine.repository._swap

        def reject_once(*args):
            if len(attempts) == 0:
                attempts.append(True)
                raise Conflict("test")
            self.assertTrue(legacy.exists())
            return publish(*args)

        attempts = []
        with (
            patch.object(engine.repository, "_swap", side_effect=reject_once),
            patch("sync.engine.time.sleep"),
        ):
            engine.archive(full=True, collect=migrate)
        self.assertEqual(len(calls), 1)
        self.assertFalse(legacy.exists())
        self.assertTrue((self.paths.data / "progress/legacy/tester" / rel).exists())
        self.assertTrue((self.paths.shared / "@wecom" / account / rel).exists())
        build(self.ctx).engine().archive()
        self.assertIn(
            "同步 增量 · 解密 0 条 · 本地读取 0 条 · 加密 0 条", self.output.getvalue()
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
