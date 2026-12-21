"""Offline search contracts, using synthetic candidates and a temporary index."""

import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from search import cli, provenance
from search.qmd import QmdBackend
from search.service import Candidate, search
from sources.wecom.provenance import chat
from archive.origins import wrap


DAY = """# 企业微信 · 单聊 · Review · 2026-12-17

## 09:10:00 · Alice

> Alpha beta

## 19:20:00 · Bob

> Alpha revised beta

"""


class SearchTests(unittest.TestCase):
    def test_hit_is_atomic(self):
        row = {"file": "qmd://shared/@wecom/account/2026-12-17.md", "line": 9}
        chat(row, DAY, "Alpha beta", True)
        self.assertEqual(row["line"], 5)
        self.assertEqual(row["sender"], "Alice")
        self.assertEqual(row["timestamp"], "2026-12-17T09:10:00+08:00")
        self.assertEqual(row["snippet"].strip(), "> Alpha beta")

    def test_relevance_prefers_supplied_line_and_semantic_fallback_keeps_it(self):
        for text, newest in [("Alpha", False), ("Alpha", True), ("similar", True)]:
            with self.subTest(text=text, newest=newest):
                row = {"file": "qmd://shared/@wecom/account/2026-12-17.md", "line": 9}
                chat(row, DAY, text, newest)
                self.assertEqual((row["line"], row["sender"]), (9, "Bob"))
                self.assertEqual(row["timestamp"], "2026-12-17T19:20:00+08:00")

    def test_session_matches_are_consistent(self):
        doc = """---
session_id: "abc"
date: "2026-05-11"
---
# Alpha beta
## User [2026-05-11T01:00:00Z]
Alpha beta
## Assistant [2026-05-11T02:00:00Z]
Alpha revised beta"""
        for line, newest in [(5, False), (9, True)]:
            row = {"file": "qmd://shared/alpha/sessions/codex/a.md", "line": line}
            provenance.session(row, doc, "Alpha beta", newest)
            self.assertEqual((row["source"], row["role"]), ("codex", "user"))
            self.assertEqual((row["line"], row["session_id"]), (7, "abc"))
            self.assertEqual(row["timestamp"], "2026-05-11T01:00:00Z")
            self.assertEqual(row["snippet"], "Alpha beta")

    def test_alternate_backend_plugin_and_sort_after_expansion(self):
        def resolve(parts):
            self.assertEqual(parts[0], "notes")
            return provenance.document

        def candidates(op, text, limit):
            self.assertEqual((op, text, limit), ("lookup", "Project X", None))
            for n in range(12):
                name = f"notes/{n}.md"
                doc = wrap(
                    b"Project X",
                    [{"event_at": f"2026-01-{n + 1:02}T00:00:00+00:00"}],
                ).decode()
                yield Candidate({"file": name}, "shared", f"alpha/{name}", doc)

        output = io.StringIO()
        with redirect_stdout(output):
            cli.query(
                SimpleNamespace(candidates=candidates),
                SimpleNamespace(resolver=resolve),
                "beta",
                1,
                "lookup",
                ["Project", "--sort", "time", "X"],
            )
        rows = json.loads(output.getvalue())
        self.assertEqual(
            [x["file"] for x in rows], [f"notes/{i}.md" for i in range(11, 3, -1)]
        )
        self.assertTrue(all(x["machine"] == "alpha" for x in rows))

    def test_shared_account_and_stable_ties(self):
        def resolve(parts):
            self.assertEqual(parts[0], "@wecom")
            return chat

        name = "@wecom/account/2026-12-17.md"
        rows = [
            Candidate({"file": name, "rank": n, "line": 9}, "shared", name, doc)
            for n, doc in enumerate([None, DAY, DAY])
        ]
        backend = Mock()
        backend.candidates.return_value = iter(rows)
        hits = search(
            backend, SimpleNamespace(resolver=resolve), "beta", "query", "x", True, 3
        )
        self.assertEqual([r["rank"] for r in hits], [1, 2, 0])
        self.assertTrue(all(r["machine"] is None for r in hits))
        self.assertEqual(hits[-1]["time_basis"], "unknown")

    def test_uninstalled_source_keeps_portable_document_metadata(self):
        backend = Mock()
        doc = wrap(b"archived", [{"event_at": "2026-12-17T00:00:00Z"}]).decode()
        backend.candidates.return_value = [
            Candidate({"file": "notes/a.md"}, "local", "notes/a.md", doc)
        ]
        registry = Mock()
        registry.resolver.return_value = provenance.generic
        hit, = search(backend, registry, "beta", "search", "archived", False, 1)
        registry.resolver.assert_called_once_with(("notes", "a.md"))
        self.assertEqual(hit["time_basis"], "event")
        self.assertEqual(hit["machine"], "beta")

    def test_qmd_only_reads_matching_active_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cache = root / "cache"
            (cache / "qmd").mkdir(parents=True)
            db = cache / "qmd/index.sqlite"
            with closing(sqlite3.connect(db)) as con:
                con.executescript("""
                CREATE TABLE documents(collection, path, active, hash);
                CREATE TABLE content(hash, doc);
                INSERT INTO documents VALUES
                    ('local','notes/a.md',1,'0123456789'),
                    ('local','notes/b.md',0,'0123456789');
                INSERT INTO content VALUES ('0123456789','indexed snapshot');
                """)
            rows = [
                {"file": "qmd://local/notes/a.md", "docid": "#012345"},
                {"file": "qmd://local/notes/a.md", "docid": "#abcdef"},
                {"file": "qmd://local/notes/b.md", "docid": "#012345"},
                {"file": "qmd://shared/notes/a.md", "docid": "#012345"},
            ]
            ctx = SimpleNamespace(
                paths=SimpleNamespace(
                    local=root,
                    shared=root,
                    data=root,
                    cache=cache,
                    node="node",
                    qmd="qmd",
                    private=root,
                ),
                run=Mock(return_value=SimpleNamespace(stdout=json.dumps(rows))),
                env={"QMD_CONFIG_DIR": str(root / "config")},
            )
            backend = QmdBackend(ctx)
            for op, n, command in [
                ("lookup", 8, ["search", "test", "--json", "-n", "8"]),
                (
                    "query",
                    None,
                    ["query", "lex: test\nvec: test", "--no-rerank", "--json", "--all"],
                ),
                ("vsearch", 4, ["query", "vec: test", "--no-rerank", "--json", "-n", "4"]),
            ]:
                found = list(backend.candidates(op, "test", n))
                self.assertEqual(ctx.run.call_args.args[0], ["node", "qmd", "--index", "index", *command])
                self.assertEqual(
                    [x.doc for x in found], ["indexed snapshot", None, None, None]
                )


if __name__ == "__main__":
    unittest.main()
