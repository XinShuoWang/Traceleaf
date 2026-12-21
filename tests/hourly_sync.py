"""Hourly Git storage with local daily pages, synthetic messages and a real bare repo."""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extensions import GitFixture, applied
from lark_sync import CHAT, DAY, REL, append, writer

from app.wiring import build
from archive.changes import ChangeSet
from commands.wecom import contact
from sources.lark.messages import normalize
from sources.wecom.messages import block

WE_ACCOUNT = "e" * 64
WE_REL = f"@wecom/{WE_ACCOUNT}/direct/{CHAT}/{DAY}.md"
AM, PM = "2026/12/17/11", "2026/12/17/13"


def afternoon(app, second, text):
    day, message = normalize({
        "message_id": f"om_pm_{second}",
        "create_time": f"{DAY}T05:30:{second:02}Z",
        "content": text,
        "sender": {"name": "Bob"},
    })
    writer(app).append_day("group", CHAT, day, "项目消息", [message])


def wecom(app, *entries):
    paths = app.ctx.paths
    records = app.registry.specs["wecom"].records
    account = records.writer(paths, ChangeSet(paths), None).for_account(WE_ACCOUNT)
    messages = [
        block({"user_name": "Alice", "msg_type": "text", "text": {"content": text},
               "send_time": f"{DAY} {clock}"})
        for clock, text in entries
    ]
    account.append_day("direct", CHAT, DAY, "企业微信 · 单聊 · Alice · " + DAY, messages)


class HourlySync(GitFixture):
    def setUp(self):
        super().setUp()
        self.alpha = build(self.a, indexer=self.index)
        self.beta = build(self.b, indexer=self.index)

    def records(self, app):
        """Inspect the actual committed tree independently of the local manifest."""
        engine = app.engine()
        tree = engine.repository.load(None, create=False).entries
        records = {}
        for name, oid in tree.items():
            if not name.endswith(b".tl"):
                continue
            self.assertRegex(name, rb"^[0-9]{4}/[0-9]{2}/[0-9]{2}/[0-9]{2}/[0-9a-f]{64}\.tl$")
            ct = next(engine.repository.blobs([(name,oid)]))[1]
            self.assertNotIn(b"Probe", ct)
            _, plain = engine.vault.open_record(name, ct)
            logical, body = engine.vault.decode(name, plain)
            key = logical.decode(), name.rsplit(b"/", 1)[0].decode()
            self.assertNotIn(key, records)
            records[key] = (oid, body)
        return records

    def seed(self):
        append(writer(self.alpha), "Alice", 1, "MorningProbe")
        afternoon(self.alpha, 2, "AfternoonProbe")
        repeated = ("11:59:59", "MorningProbe")
        wecom(self.alpha, repeated, repeated, ("13:00:00", "AfternoonProbe"))
        self.alpha.job("sync")
        self.beta.job("sync")

    def test_two_hours_per_chat_and_one_daily_file_after_restore(self):
        self.seed()
        records = self.records(self.beta)
        self.assertEqual(set(records), {(p, h) for p in (REL, WE_REL) for h in (AM, PM)})
        for path, copies in ((REL, 1), (WE_REL, 2)):
            morning, afternoon_body = records[path, AM][1], records[path, PM][1]
            self.assertEqual(morning.count(b"MorningProbe"), copies)
            self.assertNotIn(b"AfternoonProbe", morning)
            self.assertEqual(afternoon_body.count(b"AfternoonProbe"), 1)
            self.assertNotIn(b"MorningProbe", afternoon_body)
            self.assertEqual((self.a.paths.shared / path).read_bytes(),
                             (self.b.paths.shared / path).read_bytes())
        for host in (self.a, self.b):
            paths = {p.relative_to(host.paths.shared).as_posix()
                     for p in host.paths.shared.rglob("*.md")}
            self.assertEqual(paths, {REL, WE_REL})

    def test_backfill_reads_and_rewrites_only_the_changed_hour(self):
        self.seed()
        previous = self.records(self.alpha)
        for path, change in [
            (REL, lambda: append(writer(self.alpha), "Alice", 3, "LateProbe")),
            (WE_REL, lambda: wecom(self.alpha, ("11:25:01", "LateProbe"))),
        ]:
            with self.subTest(path=path):
                change()
                sender = self.alpha.engine()
                with patch.object(sender.vault, "encrypt", wraps=sender.vault.encrypt) as put:
                    sender.archive()
                self.assertEqual(put.call_count, 1)
                updated = self.records(self.alpha)
                self.assertEqual(updated.keys(), previous.keys())
                self.assertEqual({k for k in updated if updated[k][0] != previous[k][0]},
                                 {(path, AM)})
                reader = self.beta.engine()
                with patch.object(reader.vault, "open_record", wraps=reader.vault.open_record) as opened:
                    reader.archive()
                self.assertEqual(opened.call_count, 1)
                self.assertTrue(opened.call_args.args[0].startswith((AM + "/").encode()))
                self.assertEqual(applied(reader), applied(sender))
                page = (self.b.paths.shared / path).read_bytes()
                self.assertEqual(page, (self.a.paths.shared / path).read_bytes())
                self.assertEqual(page.count(b"LateProbe"), 1)
                self.assertEqual(page.count(b"AfternoonProbe"), 1)
                previous = updated

    def test_partial_local_page_cannot_erase_an_archived_hour(self):
        self.seed()
        original = self.records(self.alpha)
        engine = self.alpha.engine()
        previous = applied(engine)
        local = self.a.paths.shared / REL
        local.write_bytes(original[REL, AM][1])
        with self.assertRaisesRegex(ValueError, "sync --full"):
            engine.archive()
        self.assertEqual(engine.repository.load(None, create=False).token, previous)
        self.assertEqual(applied(engine), previous)
        self.alpha.job("sync", full=True)
        self.assertEqual(local.read_bytes(), (self.b.paths.shared / REL).read_bytes())
        self.assertEqual(self.records(self.alpha), original)
        self.assertEqual(applied(engine), previous)

    def test_changed_remote_hour_cannot_mask_a_missing_local_sibling(self):
        self.seed()
        local = self.b.paths.shared / REL
        local.write_bytes(self.records(self.beta)[REL, AM][1])
        append(writer(self.alpha), "Alice", 5, "UpdatedAM")
        self.alpha.job("sync")
        engine = self.beta.engine()
        previous = applied(engine)
        remote = applied(self.alpha.engine())
        self.assertNotEqual(remote, previous)
        # The incoming 11:00 fragment alone matches the truncated page after merge.
        # That digest match must not silently certify a page missing 13:00.
        with self.assertRaisesRegex(ValueError, "sync --full"):
            engine.archive()
        self.assertEqual(applied(engine), previous)
        self.assertEqual(engine.repository.load(None, create=False).token, remote)
        self.beta.job("sync", full=True)
        self.assertEqual(local.read_bytes(), (self.a.paths.shared / REL).read_bytes())
        self.assertEqual(applied(engine), remote)

    def test_overlapping_writers_keep_each_others_hours_after_rejected_push(self):
        self.seed()
        append(writer(self.alpha), "Alice", 5, "NewAMProbe")
        afternoon(self.beta, 6, "NewPMProbe")
        engine = self.beta.engine()
        publish = engine.repository._swap
        attempts = []

        def racing_publish(rev, *args):
            attempts.append(args[0])
            if len(attempts) == 1:
                self.alpha.job("sync")
            return publish(rev, *args)

        with (
            patch.object(engine.repository, "_swap", side_effect=racing_publish),
            patch("sync.engine.time.sleep"),
        ):
            engine.archive()
        self.assertEqual(len(attempts), 2)
        self.assertNotEqual(*attempts)
        revision = applied(engine)
        restored = build(self.host("restored"), indexer=self.index)
        expected = (self.b.paths.shared / REL).read_bytes()
        for probe in (b"NewAMProbe", b"NewPMProbe", b"MorningProbe", b"AfternoonProbe"):
            self.assertEqual(expected.count(probe), 1)
        for app in (self.alpha, self.beta, restored):
            app.job("sync")
            self.assertEqual((app.ctx.paths.shared / REL).read_bytes(), expected)
            self.assertEqual(applied(app.engine()), revision)

    def test_plain_note_keeps_its_original_hour(self):
        source = self.a.paths.local / "documents/notes.md"
        source.parent.mkdir(exist_ok=True)
        source.write_text("DocumentProbe")
        self.alpha.job("sync")
        first = set(self.records(self.alpha))
        source.write_text("DocumentProbeEdited")
        self.alpha.job("sync")
        self.beta.job("sync")
        self.assertEqual(set(self.records(self.beta)), first)
        page = self.b.paths.shared / "alpha/documents/notes.md"
        self.assertEqual(page.read_bytes(), source.read_bytes())

    def test_contact_deletion_keeps_hourly_chats_and_updates_remote_cache(self):
        self.seed()
        before = self.records(self.alpha)
        contact(self.a, self.alpha, ["add", "--id", "UserProbe"])
        self.alpha.job("sync")
        self.beta.job("sync")
        self.assertIn("UserProbe", json.loads(self.b.paths.book.read_text()))
        self.assertEqual(len(self.records(self.beta)), len(before) + 1)
        contact(self.a, self.alpha, ["remove", "--id", "UserProbe"])
        engine = self.beta.engine()
        with patch.object(engine.vault, "open_record", wraps=engine.vault.open_record) as opened:
            engine.archive()
        opened.assert_not_called()
        self.assertEqual(json.loads(self.b.paths.book.read_text()), {})
        self.assertEqual(self.records(self.beta), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
