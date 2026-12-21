"""Only visible, managed Markdown participates in local inventory and sync."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extensions import GitFixture
from app.wiring import build
from archive.changes import ChangeSet
from search.qmd import QmdBackend
from utils.filesystem import write


class DirectoryTests(GitFixture):
    def test_direct_notes(self):
        app = build(self.a, indexer=self.index)
        notes = self.a.paths.local / "documents"
        original = "周会记录".encode()
        for name in ("a.md", "项目/b.md", ".private/x.md", "skip.pdf"):
            write(notes / name, original)
        write(self.root / "outside.md", b"private")
        (notes / "symlink.md").symlink_to(self.root / "outside.md")
        write(self.a.paths.local / "elsewhere/x.md", b"private")
        self.assertEqual(
            set(ChangeSet(self.a.paths).inventory()), {notes / "a.md", notes / "项目/b.md"}
        )
        other = build(self.b, indexer=self.index)
        for body in (original, b"edited"):
            write(notes / "a.md", body)
            app.job("sync")
            other.job("sync")
            dest = self.b.paths.shared / "alpha"
            self.assertEqual((dest / "documents/a.md").read_bytes(), body)
            self.assertEqual((dest / "documents/项目/b.md").read_bytes(), original)
            self.assertEqual(len(list(dest.rglob("*.md"))), 2)

    def test_root_symlink_rejected_before_upload(self):
        local = self.a.paths.local
        local.rmdir()
        local.symlink_to(self.root / "incoming")
        write(self.root / "incoming/documents/file.md", b"outside")
        with self.assertRaises(ValueError):
            ChangeSet(self.a.paths).inventory()

    def test_no_external_collections(self):
        with self.assertRaises(ValueError):
            QmdBackend(self.a).raw("collection", "add", str(self.root))
        with self.assertRaises(ValueError):
            QmdBackend(self.a).read("qmd://local/documents/a.md?index=other")
        with self.assertRaises(ValueError):
            QmdBackend(self.a).embed("--index=other")


if __name__ == "__main__":
    unittest.main()
