"""Check the public launchers without installing a runtime or contacting a service."""

import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class HelpTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "test project"
        self.root.mkdir()
        for name in ("traceleaf", "config.example.json"):
            shutil.copy2(ROOT / name, self.root)
        for name in ("src", "skills"):
            (self.root / name).symlink_to(ROOT / name)

    def output(self, *args, script="traceleaf"):
        result = subprocess.run(
            ["sh", self.root / script, *args], capture_output=True, text=True,
            cwd=self.root.parent, env=dict(os.environ, TRACELEAF_HOME=str(self.root)),
            timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertNotIn("\x1b", result.stdout)
        for line in result.stdout.splitlines():
            width = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in line)
            self.assertLessEqual(width, 80, line)
        return result.stdout

    def test_overview(self):
        overview = self.output()
        self.assertNotRegex(overview, r"(?m)^  (add|organize) ")
        for flag in ("--h", "-h", "--help", "help"):
            self.assertEqual(self.output(flag), overview)
        for text in ("Traceleaf", "用法", "示例", "init", "watch", "search", "migrate-wecom"):
            self.assertIn(text, overview)
        for topic in re.findall(r"^  ([a-z-]+)  +", overview, re.M):
            self.assertIn("./traceleaf " + topic, self.output("help", topic))
        self.assertFalse((self.root / "runtime").exists())

    def test_command_help_before_init(self):
        for topic, option in [
            ("search", "--sort"), ("lookup", "JSON"),
            ("watch", "--daemon"), ("run", "--full"), ("contact", "--id"),
            ("compress", "--apply"), ("lark", "login"),
        ]:
            with self.subTest(topic=topic):
                page = self.output("help", topic)
                self.assertIn("./traceleaf " + topic, page)
                self.assertIn(option, page)
                for flag in ("--help", "-h", "--h"):
                    self.assertEqual(self.output(topic, flag), page)

    def test_help_does_not_run_the_command(self):
        runtime = self.root / "runtime/python/bin/python3"
        runtime.parent.mkdir(parents=True)
        runtime.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
        runtime.chmod(0o700)
        for topic in ("init", "keygen", "collect", "sync", "index", "mcp"):
            self.assertIn("./traceleaf " + topic, self.output(topic, "--help"))
        self.assertFalse((self.root / "data").exists())
        for topic in ("git", "qmd", "wecom"):
            self.assertEqual(self.output(topic, "--help").splitlines()[-2:], [topic, "--help"])
        self.assertEqual(self.output("search", "--", "--h").splitlines()[-3:], ["search", "--", "--h"])

    def test_skill_help_matches_its_command_subset(self):
        script = "skills/traceleaf/scripts/traceleaf"
        usage = self.output("--h", script=script)
        self.assertEqual(usage, self.output("--help", script=script))
        self.assertIn("lookup", usage)
        self.assertNotIn("keygen", usage)


if __name__ == "__main__":
    unittest.main()
