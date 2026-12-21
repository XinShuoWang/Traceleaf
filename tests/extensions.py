"""Cross-version and failure tests. Uses a local bare Git repo and an in-memory index spy."""

import base64
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools/pylib")]

from app.wiring import build, builtins
from archive.records import MachinePages, PageWriter, json_object
from archive.shared import Plan
from archive.validation import safe
from context import Context
from search.provenance import document
from search.service import Candidate, search
from sources.base import SourceSpec
from sources.registry import Registry
from archive.origins import wrap
from utils.filesystem import write


class Notes:
    def available(self):
        return True

    def collect(self, writer):
        assert not hasattr(writer, 'ctx') and not hasattr(writer, 'book')
        origin = {"source": "test", "event_at": "2026-12-10T01:02:03Z"}
        writer.write_page("a.md", wrap(b"sample", [origin]))
        writer.save_checkpoint({"cursor": 42})


def notes(collector=None):
    return SourceSpec("notes", collector, MachinePages("notes", "notes.json"), document)


class SharedNotes:
    """Minimal shared plugin for verifying routing without any built-in source."""
    folder = "@notes"

    def register(self, rules):
        rules.namespace(self.folder, self)

    def writer(self, paths, changes, catalogs):
        return PageWriter(paths.shared / self.folder, None, json_object, changes.write)

    def validate(self, rel, data):
        if rel != "daily.md":
            raise ValueError("unsupported note")

    def destination(self, paths, rel):
        return safe(paths.shared / self.folder / rel)

    def merge(self, current, rel, incoming):
        dst = self.destination(current.paths, rel)
        local = dst.read_text().splitlines() if dst.exists() else []
        merged = sorted(set(local + incoming.read_text().splitlines()))
        current.changes.write(dst, "\n".join(merged).encode())

    def plan(self, current):
        return Plan()

    def records(self, current, plan):
        for page in current.changes.changed_pages(current.paths.shared / self.folder):
            yield page.relative_to(current.paths.shared).as_posix(), page


def applied(engine):
    from storage.manifest import Manifest
    m = Manifest(engine.snapshot, engine.vault)
    m.load()
    return m.current.token if m.current else None


class GitFixture(unittest.TestCase):
    """Two isolated clients, a temporary bare repository and no installed tools."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.enterContext(patch.dict(os.environ, HOME=str(self.root / "empty")))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.stderr = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.remote = self.root / "remote.git"
        self.key = base64.urlsafe_b64encode(os.urandom(32)).decode()
        self.a, self.b = self.host("alpha"), self.host("beta")
        self.index = Mock()
        self.init_remote()

    def target(self):
        return {"type": "git", "url": str(self.remote)}

    def init_remote(self):
        self.a.run(
            [self.a.paths.git, "init", "-q", "--bare", "-b", "main", self.remote],
            env=self.a.git_env,
        )

    def host(self, name, machine=None):
        base = self.root / name
        base.mkdir()
        (base / "config.json").write_text(json.dumps({
            "machine": machine or name, "storage": self.target(), "key": self.key, "auto_embed": False,
        }))
        ctx = Context.create(base, "test")
        self.prepare_client(ctx)
        for p in (ctx.paths.local, ctx.paths.shared, ctx.paths.state):
            p.mkdir(parents=True)
        return ctx

    def prepare_client(self, ctx):
        base = ctx.paths.root
        pkg = ROOT / "runtime/git"
        if pkg.is_dir():
            (base / "runtime").mkdir()
            (base / "runtime/git").symlink_to(pkg)
        else:
            ctx.paths.git = Path(shutil.which("git"))
            for key in ("GIT_EXEC_PATH", "GIT_CONFIG_SYSTEM", "GIT_TEMPLATE_DIR"):
                ctx.git_env.pop(key, None)


class Extensions(GitFixture):
    def app(self, ctx, *specs):
        return build(ctx, registry=Registry(specs), indexer=self.index)

    def test_cross_version(self):
        reg = Registry([notes(Notes())])
        self.assertEqual(reg.detected(), ["notes"])
        self.assertIs(reg.resolver(("notes", "a.md")), document)
        self.app(self.a, notes(Notes())).job("run")
        other = self.app(self.b)
        other.job("sync")
        dest = self.b.paths.shared / "alpha/notes/a.md"
        self.assertTrue(dest.read_bytes().endswith(b"sample"))
        self.assertFalse((self.b.paths.state / "notes.json").exists())
        backend = Mock()
        backend.candidates.return_value = [
            Candidate({"file": "notes/a.md"}, "shared", "alpha/notes/a.md", dest.read_text())
        ]
        hit, = search(backend, other.registry, "beta", "lookup", "sample", True, 1)
        self.assertEqual(hit["machine"], "alpha")
        self.assertEqual(hit["source_name"], "test")
        self.assertEqual(hit["time_basis"], "event")
        write(self.b.paths.local / "documents/b.md", b"b")
        other.job("sync")
        restored = self.host("restored", "alpha")
        with self.assertRaisesRegex(ValueError, "sync"):
            self.app(restored).job("sync")
        self.assertFalse((restored.paths.state / "notes.json").exists())
        self.app(restored, notes()).job("sync")
        progress = json.loads((restored.paths.state / "notes.json").read_text())
        self.assertEqual(progress, {"cursor": 42})
        self.assertEqual((restored.paths.shared / "beta/documents/b.md").read_bytes(), b"b")

    def test_shared_policy_merges_without_builtin_sources(self):
        def pages(ctx):
            return ctx.paths.shared / "@notes/daily.md"

        a = self.app(self.a, SourceSpec("shared", None, SharedNotes(), document))
        b = self.app(self.b, SourceSpec("shared", None, SharedNotes(), document))
        for current, ctx, text in [(a, self.a, b"alpha"), (b, self.b, b"beta")]:
            writer = current.registry.specs["shared"].records.writer(
                ctx.paths, current.engine().snapshot.changes, None
            )
            writer.write_page("daily.md", text)
            current.job("sync")
        a.job("sync")
        self.assertEqual(pages(self.a).read_bytes(), b"alpha\nbeta")
        self.assertEqual(pages(self.a).read_bytes(), pages(self.b).read_bytes())
        with self.assertRaisesRegex(ValueError, "共享"):
            self.app(self.a).engine().archive()

    def test_bad_local_contacts_only_fail_one_source(self):
        client = Mock()
        client.authorized.return_value = True
        specs = [s for s in builtins(self.a, api=client) if s.name == "wecom"]
        self.a.paths.book.write_text("{")
        app = self.app(self.a, *specs, notes(Notes()))
        with self.assertRaisesRegex(ValueError, "wecom"):
            app.job("collect")
        self.assertTrue((self.a.paths.local / "notes/a.md").exists())
        self.index.assert_called_once()
        self.assertEqual(self.a.paths.book.read_text(), "{")
        client.call.assert_not_called()

    def test_recovery_after_publish(self):
        p = self.a.paths.local / "documents/a.md"
        write(p, b"v1")
        app = self.app(self.a)
        app.job("sync")
        write(p, b"v2")
        engine = app.engine()
        with patch.object(engine.snapshot, "finish", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(ValueError, "本地"):
                engine.archive()
        other = self.app(self.b)
        other.job("sync")
        dest = self.b.paths.shared / "alpha/documents/a.md"
        self.assertEqual(dest.read_bytes(), b"v2")
        write(p, b"v3")
        app.job("sync")
        other.job("sync")
        self.assertEqual(dest.read_bytes(), b"v3")

    def test_recovery_checks_remote_revert(self):
        p = self.a.paths.local / "documents/a.md"
        write(p, b"v1")
        app = self.app(self.a)
        app.job("sync")
        write(p, b"v2")
        engine = app.engine()
        with patch.object(engine.snapshot, "finish", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(ValueError, "本地"):
                engine.archive()

        twin = self.host("replacement", "alpha")
        second = self.app(twin)
        second.job("sync")
        write(twin.paths.local / "documents/a.md", b"v1")
        second.job("sync")
        write(p, b"v3")
        with self.assertRaisesRegex(ValueError, "同一 machine"):
            app.engine().archive()
        self.assertEqual(p.read_bytes(), b"v3")
        self.app(self.b).job("sync")
        self.assertEqual((self.b.paths.shared / "alpha/documents/a.md").read_bytes(), b"v1")

    def test_real_double_writer_conflict(self):
        other = self.host("other", "alpha")
        p = self.a.paths.local / "documents/a.md"
        write(p, b"initial")
        app = self.app(self.a)
        app.job("sync")
        second = self.app(other)
        second.job("sync")
        write(p, b"local")
        write(other.paths.local / "documents/a.md", b"other")
        second.job("sync")
        with self.assertRaisesRegex(ValueError, "同一 machine"):
            app.engine().archive()
        self.assertEqual(p.read_bytes(), b"local")

    def test_scoped_writer(self):
        app = self.app(self.a, notes())
        writer = notes().records.writer(self.a.paths, app.engine().snapshot.changes, None)
        for name in ("../x.md", "a/../b.md", "/a.md", "a.txt", ".x.md", "foo/.bar/a.md"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                writer.write_page(name, b"test")
        write(self.a.paths.shared / "@mail/inbox.md", b"unregistered")
        with self.assertRaisesRegex(ValueError, "共享"):
            app.engine().archive()

    def test_no_checkpoint_leak_or_auth_bypass(self):
        write(self.a.paths.state / "private.json", b"{}")
        app = self.app(self.a)
        app.job("sync")
        twin = self.host("twin", "alpha")
        self.app(twin).job("sync")
        self.assertFalse((twin.paths.state / "private.json").exists())
        snap = app.engine().snapshot
        for path, body in [("@state/beta/other.json", b"[]"), ("@state/beta/../x.json", b"{}"),
                           ("@state/alpha/unknown.json", b"{}"), ("@unknown/foo.md", b"x")]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                snap.validate(path, body, incoming=True)
        self.assertFalse(snap.validate("@state/beta/other.json", b"{}", incoming=True))
        with self.assertRaises(ValueError):
            snap.validate("@state/beta/other.json", b"{}")

    def test_registry_rejects_collisions(self):
        with self.assertRaises(ValueError):
            Registry([notes(), notes()])
        with self.assertRaises(ValueError):
            Registry([notes(), SourceSpec("other", None, MachinePages("other", "notes.json"), document)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
