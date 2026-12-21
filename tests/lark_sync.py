"""Lark round-trips through real local Git, without an account or external CLI."""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extensions import GitFixture, applied

from app.wiring import build
from archive.changes import ChangeSet
from search.service import Candidate, search
from sources.lark.messages import normalize
from storage.paths import record_id

ACCOUNT = "a" * 32
OTHER = "b" * 32
CHAT = "c" * 32
SECOND = "d" * 32
DAY = "2026-12-17"
UNTIL = 1797483600
REL = f"@lark/{ACCOUNT}/group/{CHAT}/{DAY}.md"


def writer(app, account=ACCOUNT):
    paths = app.ctx.paths
    records = app.registry.specs["lark"].records
    return records.writer(paths, ChangeSet(paths), None).for_account(account)


def append(target, sender, second, text):
    item = {
        "message_id": f"om_fixture_{second}",
        "create_time": f"{DAY} 11:00:{second:02}",
        "sender": {"name": sender},
        "msg_type": "text",
        "content": text,
    }
    _, message = normalize(item)
    target.append_day("group", CHAT, DAY, "项目消息", [message])


class LarkSync(GitFixture):
    def test_concurrent_additions_and_independent_cursors(self):
        alpha = build(self.a, indexer=self.index)
        beta = build(self.b, indexer=self.index)
        first, second = writer(alpha), writer(beta)
        append(first, "Alice", 1, "OriginalProbe")
        first.save_checkpoint({CHAT: UNTIL - 60})
        alpha.job("sync")
        beta.job("sync")
        self.assertEqual(second.load_checkpoint(), {CHAT: UNTIL - 60})

        append(first, "Alice", 2, "AlphaProbe")
        append(second, "Bob", 3, "BetaProbe")
        first.save_checkpoint({CHAT: UNTIL, SECOND: UNTIL - 20})
        second.save_checkpoint({CHAT: UNTIL - 30, SECOND: UNTIL})
        writer(beta, OTHER).save_checkpoint({CHAT: UNTIL - 90})

        # Advance the real remote after beta stages its update, forcing a retry.
        engine = beta.engine()
        publish = engine.repository._swap
        attempts = []

        def publish_late(rev, *args):
            attempts.append(args[0])
            if len(attempts) == 1:
                alpha.job("sync")
                # Keep Git's expected rejection off the test runner's stderr.
            return publish(rev, *args)

        with (
            patch.object(engine.repository, "_swap", side_effect=publish_late),
            patch("sync.engine.time.sleep"),
        ):
            engine.archive()
        self.assertEqual(len(attempts), 2)
        self.assertNotEqual(attempts[0], attempts[1])
        revision = applied(engine)
        alpha.job("sync")
        beta.job("sync")
        fresh = build(self.host("restored"), indexer=self.index)
        fresh.job("sync")
        page = (self.a.paths.shared / REL).read_bytes()
        for needle in (b"OriginalProbe", b"AlphaProbe", b"BetaProbe"):
            self.assertEqual(page.count(needle), 1)
        for app in (alpha, beta, fresh):
            self.assertEqual(applied(app.engine()), revision)
            self.assertEqual((app.ctx.paths.shared / REL).read_bytes(), page)
            self.assertEqual(writer(app).load_checkpoint(), {CHAT: UNTIL, SECOND: UNTIL})
            self.assertEqual(writer(app, OTHER).load_checkpoint(), {CHAT: UNTIL - 90})

        tree = engine.repository.load(None, create=False).entries
        name = engine.vault.name(REL.encode(), "2026/12/17/11")
        self.assertIn(name, tree)
        leaf = record_id(name)
        sealed = next(engine.repository.blobs([(name,tree[name])]))[1]
        self.assertNotIn(b"BetaProbe", sealed)
        with self.assertRaises(ValueError):
            engine.vault.open_record(leaf, sealed)
        _, raw = engine.vault.open_record(name, sealed)
        self.assertEqual(engine.vault.decode(name, raw), (REL.encode(), page))

    def test_restore_and_search_without_cli(self):
        source = build(self.a, indexer=self.index)
        target = writer(source)
        append(target, "Alice", 1, "SearchProbe")
        append(target, "Bob", 2, "SearchProbe updated")
        source.job("sync")

        reader = build(self.b, indexer=self.index)
        reader.job("sync")
        page = (self.b.paths.shared / REL).read_text()
        backend = Mock()
        row = {"file": "qmd://shared/" + REL, "line": 1}
        backend.candidates.return_value = [Candidate(row, "shared", REL, page)]
        hit, = search(backend, reader.registry, "beta", "lookup", "SearchProbe", True, 1)
        self.assertIsNone(hit["machine"])
        self.assertEqual(hit["source"], "飞书")
        self.assertEqual(hit["sender"], "Bob")
        self.assertEqual(hit["message_id"], "om_fixture_2")
        self.assertEqual(hit["chat_type"], "group")
        self.assertEqual(hit["source_name"], "项目消息")
        self.assertEqual(hit["time_basis"], "message")
        self.assertEqual(hit["timestamp"], f"{DAY}T11:00:02+08:00")
        self.assertIn("SearchProbe updated", hit["snippet"])

    def test_reject_invalid_scopes_and_remote_paths(self):
        app = build(self.a, indexer=self.index)
        for invalid in ("../outside", "a" * 31, ACCOUNT + "/../" + OTHER):
            with self.subTest(account=invalid), self.assertRaises(ValueError):
                writer(app, invalid)
        append(writer(app), "Alice", 1, "BodyProbe")
        raw = (self.a.paths.shared / REL).read_bytes()
        snapshot = app.engine().snapshot
        self.assertTrue(snapshot.validate(REL, raw, incoming=True))
        for invalid in (
            REL.replace(ACCOUNT, "account"),
            REL.replace(CHAT, "../" + CHAT),
            REL.replace(CHAT, "unhashed-chat-name"),
            REL.replace("/group/", "/unspecified/"),
            REL.replace("/group/", "/p2p/"),
            REL.replace(DAY, "2026-12-18"),
            REL.replace(DAY, "today"),
            REL + ".json",
        ):
            with self.subTest(path=invalid), self.assertRaises(ValueError):
                snapshot.validate(invalid, raw, incoming=True)

    def test_checkpoints_accept_only_hashed_streams_and_positive_seconds(self):
        app = build(self.a, indexer=self.index)
        target = writer(app)
        target.save_checkpoint({CHAT: UNTIL})
        snapshot = app.engine().snapshot
        path = f"@lark/{ACCOUNT}/lark.json"
        for bad in ({"oc_unhashed": UNTIL}, {CHAT: True}, {CHAT: -1}, {CHAT: "123"}):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):
                    target.save_checkpoint(bad)
                with self.assertRaises(ValueError):
                    snapshot.validate(path, json.dumps(bad).encode(), incoming=True)
                self.assertEqual(target.load_checkpoint(), {CHAT: UNTIL})


if __name__ == "__main__":
    unittest.main(verbosity=2)
