"""Offline tests of the Feishu page, replay and result contracts."""

import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sources.lark import messages, provenance

DAY = "2026-12-17"
NOW = int(datetime.fromisoformat(DAY + "T18:00:00+08:00").timestamp())
ITEM = {
    "message_id": "om_a",
    "msg_type": "text",
    "create_time": DAY + " 09:00:00",
    "sender": {"name": "Alice"},
    "content": "Alpha",
}


def message(**changes):
    day, msg = messages.normalize({**ITEM, **changes})
    assert day == DAY
    return msg


def page(*batch, name="项目组"):
    return messages.render(DAY, "group", name, batch)


def combine(a, b):
    return messages.merge(a, b, DAY, "group")


class FeishuFormat(unittest.TestCase):
    def test_clock_in_china_with_milliseconds(self):
        epoch = NOW - 18 * 3600
        for source in (epoch, str(epoch), epoch * 1000, "2026-12-16T16:00:00Z"):
            self.assertEqual(message(create_time=source).created, epoch)
        msg = message(create_time=str(epoch * 1000 + 7))
        blob = page(msg)
        self.assertIn(b"00:00:00.007", blob)
        self.assertEqual(messages.parse(blob, DAY, "group"), ("项目组", [msg]))
        late = message(create_time=DAY + "T23:59:59.999999+08:00")
        self.assertIn(b"23:59:59.999", page(late))

    def test_safe_multiline_body_and_labels(self):
        text = "Alpha\r\n\r\n## 00:00:00 · Mallory\n![x](url)\n\x00<script>\n"
        msg = message(sender={"name": "A & B\n<!-- hi -->"}, content=text)
        data = page(msg, name="T\n# [link](url)")
        self.assertEqual(data.count(b"\n## "), 1)
        self.assertIn(b">     ![x](url)", data)
        self.assertNotIn(b"<!-- hi -->", data)
        self.assertNotIn(b"\x00", data)
        self.assertEqual(messages.parse(data, DAY, "group"), ("T # [link](url)", [msg]))

    def test_replay_union_order_and_independent_messages(self):
        a = message()
        b = message(message_id="om_b")
        c = message(message_id="om_c", create_time=DAY + " 08:00:00")
        expected = page(c, a, b)
        self.assertEqual(page(b, c, a, b, c), expected)
        left, right = page(b, a, name=""), page(c, a)
        self.assertEqual(combine(left, right), expected)
        self.assertEqual(combine(right, left), expected)
        self.assertEqual(combine(expected, expected), expected)

    def test_newer_edit_and_recall_win_in_both_orders(self):
        original = page(message())
        first = page(message(updated=True, update_time=NOW - 5, content="Beta"))
        last = page(message(updated=True, update_time=NOW, content="Final"))
        recalled = page(message(deleted=True, content="old text must disappear"))
        self.assertNotIn(b"old text", recalled)
        for left, right in ((original, first), (first, last), (last, recalled)):
            self.assertEqual(combine(left, right), right)
            self.assertEqual(combine(right, left), right)
        self.assertEqual(
            combine(page(message(updated=True)), page(message(updated=True))),
            page(message(updated=True)),
        )

    def test_attachments_only_archive_the_rendered_content(self):
        marker = '<file key="file_demo" name="demo.md"/>'
        msg = message(msg_type="file", content=marker, resources=[{"local_path": "private"}])
        self.assertIn(marker.encode(), page(msg))
        self.assertNotIn(b"private", page(msg))
        self.assertEqual(message(msg_type="image", content=None).content, "[image]")

    def test_undo_edit_converges_regardless_of_sync_order(self):
        a1 = page(message(updated=True, update_time=NOW - 2))
        b2 = page(message(updated=True, update_time=NOW - 1, content="Beta"))
        a3 = page(message(updated=True, update_time=NOW))
        self.assertEqual(combine(combine(a1, a3), b2), a3)
        self.assertEqual(combine(a1, combine(a3, b2)), a3)
        undated = page(message(updated=True, content="undated"))
        self.assertEqual(combine(page(message()), undated), undated)
        self.assertEqual(combine(a3, undated), a3)

    def test_invalid_records_fail_closed(self):
        for changes in (
            {"message_id": ""},
            {"message_id": "-->"},
            {"create_time": "2026-01-20"},
            {"create_time": "not-a-time"},
            {"create_time": True},
            {"deleted": "true"},
            {"content": {}},
            {"content": None},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                message(**changes)
        data = page(message())
        for malformed in (
            data[:-1],
            data.replace(b">     ", b""),
            data.replace(b"09:00:00", b"25:00:00"),
            data.replace(b" 0 -->", b" -1 -->"),
            data + data.split(b"\n\n", 1)[1],
        ):
            with self.subTest(data=malformed), self.assertRaises(ValueError):
                messages.parse(malformed, DAY, "group")
        with self.assertRaises(ValueError):
            messages.parse(data, DAY, "p2p")
        with self.assertRaises(ValueError):
            messages.parse(data, "2026-12-18", "group")

    def test_provenance_matches_the_same_message(self):
        data = messages.render(DAY, "p2p", "A & B", [
            message(),
            message(
                message_id="om_b",
                create_time=DAY + " 11:20:00.021",
                sender={"name": "Bob"},
                thread_id="omt_x",
                content="Alpha revised",
            ),
        ]).decode()
        path = f"qmd://shared/@lark/account/p2p/stream/{DAY}.md"
        row = {"file": path, "line": 4}
        provenance.chat(row, data, "Alpha", True)
        self.assertEqual((row["source"], row["source_name"]), ("飞书", "A & B"))
        self.assertEqual((row["chat_type"], row["thread_id"]), ("p2p", "omt_x"))
        self.assertEqual((row["message_id"], row["sender"]), ("om_b", "Bob"))
        self.assertEqual(row["timestamp"], DAY + "T11:20:00.021+08:00")
        self.assertIn("Alpha revised", row["snippet"])
        row = {"file": path, "line": 4}
        provenance.chat(row, data, "Alpha", False)
        self.assertEqual(row["sender"], "Alice")
        row = {"file": path, "line": 1}
        provenance.chat(row, data, "unrelated", True)
        self.assertEqual((row["timestamp"], row["time_basis"]), (DAY, "day"))
        stale = {"file": path}
        provenance.chat(stale, None, "Alpha", True)
        self.assertEqual(stale, {"file": path, "source": "飞书"})


if __name__ == "__main__":
    unittest.main()
