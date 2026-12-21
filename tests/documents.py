"""Exercise managed Markdown with a real QMD index."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]


class DocumentTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "host"
        self.root.mkdir()
        for name in ["traceleaf", "config.example.json"]:
            shutil.copy2(SOURCE / name, self.root / name)
        shutil.copytree(SOURCE / "src", self.root / "src")
        for name in ["runtime", "tools/pylib", "tools/node/node_modules/@tobilu"]:
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).symlink_to(SOURCE / name)
        fake = self.root / "tools/node/node_modules/@wecom/cli/bin/wecom.js"
        fake.parent.mkdir(parents=True)
        fake.write_text('console.log("unauthorized")')
        config = json.loads((self.root / "config.example.json").read_text())
        config.update(machine="test", auto_embed=False)
        (self.root / "config.json").write_text(json.dumps(config))
        self.cwd = self.root.parent / "working dir"
        self.cwd.mkdir()
        self.docs = self.root / "data/local/test/documents"

    def cli(self, *args, data=b"", ok=True):
        proc = subprocess.run(
            [self.root / "traceleaf", *args],
            env=dict(os.environ, HOME=str(self.root / "empty")),
            cwd=self.cwd,
            input=data,
            check=False,
            capture_output=True,
            timeout=60,
        )
        msg = (proc.stdout + proc.stderr).decode()
        self.assertEqual(proc.returncode == 0, ok, msg)
        return msg

    def test_never_follow_top_level_link(self):
        self.docs.parent.mkdir(parents=True)
        self.docs.symlink_to(self.cwd)
        (self.cwd / "external.md").write_text("RootLinkProbe")
        self.cli("index")
        self.assertNotIn("RootLinkProbe", self.cli("search", "RootLinkProbe"))

    def test_parent_qmd_settings_do_not_override_archive(self):
        self.docs.mkdir(parents=True)
        (self.docs / "mine.md").write_text("ManagedScopeProbe")
        (self.cwd / "private.md").write_text("UnexpectedParentProbe")
        local = self.root / ".qmd"
        local.mkdir()
        (local / "index.yml").write_text(
            json.dumps(
                {"collections": {"external": {"path": str(self.cwd), "pattern": "**/*.md"}}}
            )
        )
        self.cli("index")
        self.assertNotIn("UnexpectedParentProbe", self.cli("search", "UnexpectedParentProbe"))
        self.assertIn("ManagedScopeProbe", self.cli("search", "ManagedScopeProbe"))
        self.assertFalse((local / "index.sqlite").exists())

    def test_shared_root_names_match_the_machine_rule(self):
        bad = self.root / "data/shared/bad.name/documents/x.md"
        bad.parent.mkdir(parents=True)
        bad.write_text("UnmanagedDirProbe")
        good = self.root / "data/shared/other/documents/x.md"
        good.parent.mkdir(parents=True)
        good.write_text("OtherMachineProbe")
        self.cli("index")
        self.assertNotIn("UnmanagedDirProbe", self.cli("search", "UnmanagedDirProbe"))
        self.assertIn("OtherMachineProbe", self.cli("search", "OtherMachineProbe"))

    def test_notes_and_excluded_paths(self):
        page = self.docs / "子目录" / "原文.md"
        page.parent.mkdir(parents=True)
        page.write_text("DirectNoteFirst")
        outside = self.cwd / "external.md"
        outside.write_text("SecretExternalProbe")
        (self.docs / "linked.md").symlink_to(outside)
        (self.docs / "linked").symlink_to(self.cwd)
        for p in (
            self.docs / ".hidden.md",
            self.docs / "ignore.pdf",
            self.docs.parent / "outside.md",
        ):
            p.write_bytes(outside.read_bytes())
        self.cli("add", outside, ok=False)
        self.cli("qmd", "collection", "add", self.cwd, ok=False)
        for text in ("DirectNoteFirst", "DirectNoteEdited"):
            page.write_text(text)
            self.cli("index")
            (hit,) = json.loads(self.cli("search", text, "--json"))
            self.assertEqual(hit["time_basis"], "unknown")
            self.assertEqual(page.read_text(), text)
            self.assertNotIn("SecretExternalProbe", self.cli("search", "SecretExternalProbe"))


if __name__ == "__main__":
    unittest.main()
