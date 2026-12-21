"""Round-trip the daily chat formats through sparse hourly Git partitions."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sources.lark import messages as lark
from sources.lark.records import LarkRecords
from sources.wecom import messages as wecom
from sources.wecom.records import WeComRecords

DAY = "2026-12-17"
FIRST = "2026/12/17/00"
LAST = "2026/12/17/23"
CHAT = "c" * 32
WR = "a" * 64 + f"/direct/{CHAT}/{DAY}.md"
LR = "b" * 32 + f"/group/{CHAT}/{DAY}.md"
WE = WeComRecords(None)
FE = LarkRecords()
TEXT = "quoted body\n\n## 07:00:00 · forged\n> more"


def wecom_block(time, text):
    return wecom.block({
        "msg_type": "text", "text": {"content": text},
        "send_time": f"{DAY} {time}", "user_name": "Alice",
    })


def lark_message(key, time, **changes):
    return lark.normalize({
        "message_id": key, "sender": {"name": "Alice"}, "msg_type": "text",
        "create_time": time, "content": TEXT, **changes,
    })[1]


def wecom_page(name="Peer"):
    first = wecom_block("00:00:00", TEXT)
    last = wecom_block("23:59:59", "late")
    return (f"# 企业微信 · 单聊 · {name} · {DAY}\n\n" + first * 2 + last).encode()


def lark_page(name="Team [研发] & Ops"):
    return lark.render(DAY, "group", name, [
        lark_message("om_late", DAY + "T15:59:59.999999Z", deleted=True),
        lark_message("om_early", "2026-12-16T16:00:00.002Z", thread_id="omt_1",
                     updated=True, update_time="2026-12-18T03:00:00Z"),
        lark_message("om_again", DAY + "T00:00:00.002+08:00"),
    ])


class ChatHours(unittest.TestCase):
    def test_roundtrip_sparse_partial_and_reverse_order(self):
        for policy, rel, page in ((FE, LR, lark_page()), (WE, WR, wecom_page())):
            with self.subTest(rel=rel):
                parts = policy.split_hours(rel, page)
                self.assertEqual(set(parts), {FIRST, LAST})
                self.assertEqual(parts[FIRST].count(b"quoted body"), 2)
                self.assertIn(b"forged", parts[FIRST])
                self.assertNotIn(b"forged", parts[LAST])
                self.assertEqual(policy.join_hours(rel, dict(reversed(parts.items()))), page)
                for hour, part in parts.items():
                    policy.validate(rel, part)
                    self.assertEqual(policy.join_hours(rel, {hour: part}), part)
                    self.assertEqual(policy.split_hours(rel, part), {hour: part})

    def test_all_hours_and_sparse_reassembly(self):
        rows = [wecom_block(f"{i:02}:00:00", f"event-{i}") for i in range(24)]
        daily = ("# daily\n\n" + "".join(rows)).encode()
        parts = WE.split_hours(WR, daily)
        self.assertEqual(len(parts), 24)
        self.assertEqual(WE.join_hours(WR, parts), daily)
        selected = {f"2026/12/17/{i:02}": parts[f"2026/12/17/{i:02}"] for i in (13, 2, 22)}
        self.assertEqual(WE.join_hours(WR, selected), ("# daily\n\n" + rows[2] + rows[13] + rows[22]).encode())

    def test_lark_preserves_milliseconds_edits_and_recalls(self):
        parts = FE.split_hours(LR, lark_page())
        self.assertIn(b"00:00:00.002", parts[FIRST])
        self.assertIn(b"omt_1", parts[FIRST])
        self.assertIn(b"23:59:59.999", parts[LAST])
        self.assertIn(lark.RECALLED.encode(), parts[LAST])
        self.assertNotIn(b"om_late", parts[FIRST])
        self.assertNotIn(b"om_early", parts[LAST])

    def test_wecom_legacy_and_group_titles(self):
        row = wecom_block("12:01:02", "fromLegacy").encode()
        group = WR.replace("/direct/", "/group/")
        for name in ("# daily", f"# 企业微信 · 群聊 · Group · {DAY}"):
            body = name.encode() + b"\n\n" + row
            self.assertEqual(WE.split_hours(group, body), {"2026/12/17/12": body})
            self.assertEqual(WE.join_hours(group, {"2026/12/17/12": body}), body)

    def test_reject_wrong_hour_day_or_title(self):
        for policy, rel, factory in ((FE, LR, lark_page), (WE, WR, wecom_page)):
            with self.subTest(rel=rel):
                full = factory()
                first = policy.split_hours(rel, full)[FIRST]
                other = policy.split_hours(rel, factory("Other"))[LAST]
                for bad in (
                    {}, {LAST: first}, {FIRST: full}, {FIRST: first, LAST: other},
                    {"2026/12/18/00": first}, {"2026/12/17/0": first}, {"../00": first},
                ):
                    with self.assertRaises(ValueError):
                        policy.join_hours(rel, bad)
                for wrong in ("2026-12-18", "2026-02-29", "2026-01-01/.."):
                    with self.assertRaises(ValueError):
                        policy.split_hours(rel.replace(DAY, wrong), full)

    def test_reject_wecom_malformed_body_or_time(self):
        text = wecom_page().decode()
        for bad in (
            text.replace("> > more", "more"),
            text.replace("> > more", "> text\r## 03:00:00 · injected"),
            text.replace("00:00:00", "24:00:00"),
            text.replace("23:59:59", "22:59:60"),
            text.replace("单聊", "群聊"),
            text.replace("> ## 07", "## 07"),
            "# daily\n\n",
            text.rstrip(),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                WE.split_hours(WR, bad.encode())

    def test_checkpoints_are_not_chat_pages(self):
        for policy, path in ((FE, "b" * 32 + "/lark.json"), (WE, "a" * 64 + "/wecom.json")):
            self.assertIsNone(policy.split_hours(path, b"{}"))
            with self.assertRaises(ValueError):
                policy.join_hours(path, {FIRST: b"{}"})


if __name__ == "__main__":
    unittest.main()
