"""Exercise the pinned Feishu command contract with synthetic JSON and a fixed clock."""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from archive.changes import ChangeSet
from context import Context
from sources.lark.client import Client, SessionError, identify, iso
from sources.lark.collector import LarkSource, OVERLAP, WEEK
from sources.lark.records import LarkRecords

NOW = 1797483600
CHATS = [
    {"chat_mode": "topic", "chat_id": "oc_team", "name": "Team"},
    {"chat_mode": "p2p", "chat_id": "oc_one", "name": "Peer"},
]
USER = {"available": True, "status": "needs_refresh", "openId": "ou_human"}
STATUS = {"brand": "feishu", "appId": "cli_test", "identities": {"user": USER}}


def result(payload, failed=False):
    body = json.dumps(payload).encode()
    return subprocess.CompletedProcess([], int(failed), b"" if failed else body, body if failed else b"")


def page(items, token="", *, field="messages"):
    return result({
        "ok": True,
        "identity": "user",
        "data": {field: items, "page_token": token, "has_more": bool(token)},
    })


def message(key, **extra):
    return {"message_id": key, "content": key + " body", "create_time": NOW - 12, **extra}


class Lark(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (root / "config.json").write_text('{"repo":"","machine":"test"}')
        self.ctx = Context.create(root, "test")
        self.ctx.env.update(OPENCLAW_HOME="outside", HERMES_HOME="outside",
                            LARKSUITE_CLI_PROFILE="outside", FEISHU_APP_ID="outside")
        self.api = Client(self.ctx)
        self.api.run = Mock()
        self.api.binary.parent.mkdir()
        self.api.binary.touch()
        self.api.config.parent.mkdir()
        self.api.config.write_text("{}")
        self.source = LarkSource(self.api)
        self.writer = LarkRecords().writer(self.ctx.paths, ChangeSet(self.ctx.paths), None)
        self.account = identify(STATUS)
        self.sink = self.writer.for_account(self.account.key)
        self.clock = self.enterContext(patch("sources.lark.collector.time.time", return_value=NOW))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def collect(self, responses, chats=CHATS):
        def call(args, **kwargs):
            if args[1] == "auth":
                return result(STATUS)
            if "+chat-list" in args:
                return page(chats, field="chats")
            return next(steps)

        steps = iter(responses)
        self.api.run.side_effect = call
        self.source.collect(self.writer)

    def test_private_home_optional_user_and_app_isolation(self):
        self.assertNotIn("outside", self.api.env.values())
        self.api.config.unlink()
        self.assertFalse(self.source.available())
        self.api.run.assert_not_called()
        self.assertIsNone(identify({**STATUS, "identities": {"user": {"status": "missing"}}}))
        for bad in ({"brand": "lark"}, {"appId": ""}, {"identities": {}},
                    {"identities": {"user": {**USER, "verified": False}}},
                    {"identities": {"user": {**USER, "available": False}}}):
            with self.subTest(bad=bad), self.assertRaises(SessionError):
                identify({**STATUS, **bad})
        other = identify({**STATUS, "appId": "cli_other"})
        self.assertNotEqual(other.key, self.account.key)
        self.assertNotIn("ou_human", repr(self.account))

    def test_partial_page_failure_retries_only_from_last_complete_window(self):
        self.collect([page([]), page([])])
        self.clock.return_value += 600
        error = result({"error": {"code": 999, "message": "PRIVATE"}}, failed=True)
        with self.assertRaisesRegex(ValueError, "999") as exc:
            self.collect([page([message("om_partial")], "page-two"), error,
                          page([message("om_peer")])])
        self.assertNotIn("PRIVATE", str(exc.exception))
        self.assertNotIn("oc_team", str(exc.exception))
        self.assertEqual(sorted(self.sink.load_checkpoint().values()), [NOW, NOW + 600])
        pages = list(self.ctx.paths.shared.rglob("*.md"))
        self.assertEqual(len(pages), 1)
        self.assertIn("om_peer", pages[0].read_text())
        self.clock.return_value += 10
        self.api.run.reset_mock()
        self.collect([page([message("om_partial")]), page([])])
        args = [c.args[0] for c in self.api.run.call_args_list if "+chat-messages-list" in c.args[0]]
        self.assertEqual([a[a.index("--start") + 1] for a in args],
                         [iso(NOW - OVERLAP), iso(NOW + 600 - OVERLAP)])
        self.assertEqual(set(self.sink.load_checkpoint().values()), {NOW + 610})

    def test_long_gap_catchup_does_not_truncate_to_one_week(self):
        self.collect([page([])], chats=CHATS[:1])
        self.api.run.reset_mock()
        self.clock.return_value += WEEK + 3600
        self.collect([page([message("om_gap", create_time=NOW + 60)]), page([])], chats=CHATS[:1])
        args = [c.args[0] for c in self.api.run.call_args_list if "+chat-messages-list" in c.args[0]]
        self.assertEqual(len(args), 2)
        self.assertIn(iso(NOW - OVERLAP), args[0])
        self.assertIn(iso(self.clock.return_value), args[1])
        self.assertEqual(len(list(self.ctx.paths.shared.rglob("*.md"))), 1)

    def test_thread_expansion_paginates_and_excludes_messages_outside_window(self):
        host = message("om_parent", thread_id="omt_a", thread_has_more=True)
        inline = message("om_inline", thread_id="omt_b", thread_replies=[message("om_inside")])
        self.collect([
            page([host, inline]),
            page([message("om_early", create_time=NOW - WEEK - 1), message("om_reply")], "t"),
            page([message("om_reply"), message("om_future", create_time=NOW + 1)]),
        ], chats=CHATS[:1])
        file, = self.ctx.paths.shared.rglob("*.md")
        data = file.read_text()
        self.assertEqual(data.count("om_reply body"), 1)
        self.assertIn("om_inside body", data)
        self.assertNotIn("om_early", data)
        self.assertNotIn("om_future", data)
        self.assertEqual(file.parents[1].name, "group")
        calls = [c.args[0] for c in self.api.run.call_args_list if "+threads-messages-list" in c.args[0]]
        self.assertEqual(len(calls), 2)
        self.assertIn("omt_a", calls[0])
        self.assertEqual(calls[1][-2:], ["--page-token", "t"])

    def test_bad_cursor_does_not_advance(self):
        for data in ({"messages": [], "has_more": True, "page_token": ""},
                     {"messages": [], "has_more": "false"},
                     {"messages": [], "has_more": False, "total": 1},
                     {"messages": None, "has_more": False}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.collect([result({"ok": True, "data": data, "identity": "user"})], CHATS[:1])
        with self.assertRaisesRegex(ValueError, "游标"):
            self.collect([page([], "a"), page([], "b"), page([], "a")], CHATS[:1])
        self.assertEqual(self.sink.load_checkpoint(), {})

    def test_auth_failures_abort_without_printing_responses(self):
        for response in (result({"ok": True, "identity": "bot", "data": {}}),
                         result({"error": {"type": "authentication", "message": "SECRET"}}, True),
                         result({"error": {"type": "authorization", "subtype": "missing_scope"}}, True)):
            with self.subTest(response=response), self.assertRaises(SessionError) as exc:
                self.collect([response])
            self.assertNotIn("SECRET", str(exc.exception))
        self.assertFalse(self.sink.load_checkpoint())

    def test_throttled_round_resumes_lagging_chat_first(self):
        with self.assertRaisesRegex(SessionError, "限流"):
            self.collect([page([]), result({"error": {"code": 429}}, failed=True)])
        self.assertEqual(list(self.sink.load_checkpoint().values()), [NOW])
        self.api.run.reset_mock()
        self.clock.return_value += 60
        self.collect([page([]), page([])])
        calls = [c.args[0] for c in self.api.run.call_args_list if "+chat-messages-list" in c.args[0]]
        self.assertIn("oc_one", calls[0])
        self.assertIn("oc_team", calls[1])

    def test_account_switch_prevents_publication(self):
        other = identify({**STATUS, "appId": "cli_account2"})
        with patch.object(self.api, "account", side_effect=[self.account, other, other]):
            with self.assertRaises(SessionError):
                self.collect([page([message("om_a")])])
        self.assertFalse(list(self.ctx.paths.shared.rglob("*.md")))
        self.assertFalse(self.sink.load_checkpoint())

    def test_timeout_and_bad_data_do_not_leak_into_watch_logs(self):
        self.api.run.side_effect = subprocess.TimeoutExpired("secret-chat-name", 120)
        with self.assertRaisesRegex(ValueError, "超时") as exc:
            self.api.account()
        self.assertNotIn("secret", str(exc.exception))
        with self.assertRaisesRegex(ValueError, "未完成"):
            self.collect([page([message("om_wrong", chat_id="oc_elsewhere")])], CHATS[:1])
        self.assertFalse(self.sink.load_checkpoint())


if __name__ == "__main__":
    unittest.main(verbosity=2)
