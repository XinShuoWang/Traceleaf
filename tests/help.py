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
SKILL = "skills/traceleaf/scripts/traceleaf"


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

    def invoke(self, *args, script="traceleaf"):
        return subprocess.run(
            ["sh", self.root / script, *args], capture_output=True, text=True,
            cwd=self.root.parent, env=dict(os.environ, TRACELEAF_HOME=str(self.root)),
            timeout=5,
        )

    def output(self, *args, script="traceleaf"):
        result = self.invoke(*args, script=script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertNotIn("\x1b", result.stdout)
        for line in result.stdout.splitlines():
            width = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in line)
            self.assertLessEqual(width, 80, line)
        return result.stdout

    def install_recorder(self):
        runtime = self.root / "runtime/python/bin/python3"
        runtime.parent.mkdir(parents=True)
        runtime.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
        runtime.chmod(0o700)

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
        self.assertFalse((self.root / "config.json").exists())

    def test_command_help_before_init(self):
        for topic, option in [
            ("init", "cp config.example.json config.json"),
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
        self.assertFalse((self.root / "config.json").exists())

    def test_help_does_not_run_the_command(self):
        self.install_recorder()
        for topic in ("init", "keygen", "collect", "sync", "index", "mcp"):
            self.assertIn("./traceleaf " + topic, self.output(topic, "--help"))
        self.assertFalse((self.root / "data").exists())
        self.assertFalse((self.root / "config.json").exists())
        shutil.copy2(self.root / "config.example.json", self.root / "config.json")
        for topic in ("git", "qmd", "wecom"):
            self.assertEqual(self.output(topic, "--help").splitlines()[-2:], [topic, "--help"])
        self.assertEqual(self.output("search", "--", "--h").splitlines()[-3:], ["search", "--", "--h"])

    def test_init_requires_config(self):
        result = self.invoke("init")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("缺少 config.json", result.stderr)
        self.assertIn("cp config.example.json config.json", result.stderr)
        for name in ("config.json", "runtime", "cache", "data", "tools"):
            self.assertFalse((self.root / name).exists(), name)

    def test_init_preserves_existing_config(self):
        self.install_recorder()
        config = self.root / "config.json"
        config.write_text('{"machine":"test"}')
        self.assertEqual(self.output("init").splitlines()[-1], "init")
        self.assertEqual(config.read_text(), '{"machine":"test"}')

    def test_missing_config_stops_before_running_commands(self):
        self.install_recorder()
        (self.root / "runtime/ready").touch()
        for args in (("run",), ("sync",), ("status",), ("keygen",), ("init",),
                     ("watch", "--daemon")):
            with self.subTest(args=args):
                result = self.invoke(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("config.json", result.stderr)
                self.assertIn("恢复", result.stderr)
                self.assertFalse((self.root / "config.json").exists())
                self.assertFalse((self.root / "data").exists())

    def test_init_protects_existing_data_even_without_runtime(self):
        (self.root / "data/local").mkdir(parents=True)
        result = self.invoke("init")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("恢复", result.stderr)
        self.assertNotIn("cp config.example.json", result.stderr)
        self.assertFalse((self.root / "config.json").exists())
        self.assertFalse((self.root / "runtime").exists())

    def test_init_refuses_invalid_config_before_bootstrap(self):
        config = self.root / "config.json"
        config.symlink_to("missing")
        result = self.invoke("init")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("config.json", result.stderr)
        self.assertTrue(config.is_symlink())
        self.assertFalse((self.root / "missing").exists())
        self.assertFalse((self.root / "runtime").exists())

    def test_skill_help_matches_its_command_subset(self):
        usage = self.output("--h", script=SKILL)
        self.assertEqual(usage, self.output("--help", script=SKILL))
        for item in ("lookup", "--sort", "--json", "--full", "embed", "lark", "wecom",
                     "migrate-wecom"):
            self.assertIn(item, usage)
        self.assertNotIn("keygen", usage)

    def test_skill_forwards_supported_arguments_intact(self):
        self.install_recorder()
        shutil.copy2(self.root / "config.example.json", self.root / "config.json")
        commands = [
            ("embed",), ("migrate-wecom",), ("run", "--full"), ("sync", "--full"),
            ("lark", "login"), ("lark", "install"), ("lark", "config", "init"),
            ("lark", "auth", "status"), ("lark", "auth", "logout"),
            ("wecom", "auth", "show", "--status"), ("wecom", "auth", "init"),
            ("watch", "--daemon", "1"), ("watch", "10080", "--daemon"),
            ("contact", "list"), ("contact", "search", "张 三"),
            ("contact", "remove", "--id=user"), ("contact", "add", "张三"),
            ("contact", "add", "--id", "user"), ("compress", "--dry-run"),
        ]
        for op in ("lookup", "search", "query", "vsearch"):
            commands.extend([
                (op, "项目 排期", "--json"),
                (op, "项目 排期", "--sort", "time", "--json"),
                (op, "项目 排期", "--json", "--sort", "relevance"),
            ])
        for args in commands:
            with self.subTest(args=args):
                lines = self.output(*args, script=SKILL).splitlines()
                self.assertEqual(lines[-len(args):], list(args))

    def test_skill_rejects_unsupported_commands_before_dispatch(self):
        self.install_recorder()
        shutil.copy2(self.root / "config.example.json", self.root / "config.json")
        for args in [
            ("search", "--json"), ("query", "  "), ("lookup", "-v"), ("vsearch", "a", "b"),
            ("lookup", "a", "--sort"), ("query", "a", "--sort", "date"),
            ("search", "a", "--json", "--json"), ("search", "a", "--config", "x"),
            ("vsearch", "a", "--sort", "time", "--sort", "relevance"),
            ("embed", "--force"), ("migrate-wecom", "other"), ("sync", "--force"),
            ("lark",), ("lark", "auth", "login"), ("lark", "auth logout"),
            ("lark", "login", "--scope", "extra"), ("lark", "config", "show"),
            ("wecom", "auth", "show"), ("wecom", "auth", "show --status"),
            ("wecom", "auth", "init", "--force"), ("wecom", "chat", "send"),
            ("watch", "0", "--daemon"), ("watch", "--daemon", "10081"),
            ("watch", "--stop", "--daemon"), ("compress", "--force"),
            ("contact", "unknown"), ("contact", "add", "--id"),
        ]:
            with self.subTest(args=args):
                result = self.invoke(*args, script=SKILL)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
