#!/usr/bin/env python3
"""Offline stand-in for the Lark CLI. Uses only the test project's private home."""
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
config = Path(os.environ["LARKSUITE_CLI_CONFIG_DIR"]) / "config.json"
assert config == Path(os.environ["HOME"]) / ".lark-cli/config.json"
assert os.environ["TZ"] == "Asia/Shanghai"
assert "LARKSUITE_CLI_PROFILE" not in os.environ
if args == ["config", "init"]:
    config.parent.mkdir(parents=True)
    config.write_text('{"test":true}')
    sys.exit()
assert config.is_file()
if args[:3] == ["auth", "login", "--scope"]:
    assert set(args[3].split()) == {
        "im:chat:read", "im:message:readonly", "im:message.group_msg:get_as_user",
        "im:message.p2p_msg:get_as_user", "im:message.reactions:read",
    }
    config.write_text('{"test":true,"user":"ou_TraceleafFixture"}')
    sys.exit()
if args == ["auth", "logout"]:
    config.write_text('{"test":true}')
    sys.exit()
user = json.loads(config.read_text()).get("user")
if args[:2] == ["auth", "status"]:
    print(json.dumps({
        "brand": "feishu", "appId": "cli_Fixture", "identity": "user" if user else "bot",
        "identities": {"user": {"available": bool(user), "openId": user,
                               "status": "ready" if user else "not_configured"}},
    }))
    sys.exit()

assert user and args[:3] == ["--profile", "cli_Fixture", "im"]
assert args[args.index("--as") + 1] == "user"
assert args[args.index("--format") + 1] == "json"
assert "--download-resources" not in args
cursor = args[args.index("--page-token") + 1] if "--page-token" in args else None
if args[3] == "+chat-list":
    assert args[args.index("--types") + 1] == "p2p,group"
    assert cursor in (None, "groups")
    chat = {"chat_id": "oc_Private", "chat_mode": "p2p", "name": "Peer"}
    if cursor:
        chat = {"chat_id": "oc_Project", "chat_mode": "group", "name": "Team"}
    data = {"chats": [chat], "has_more": not cursor, "page_token": "groups" if not cursor else ""}
elif args[3] == "+chat-messages-list":
    assert "--no-reactions" in args and "--start" in args and "--end" in args
    target = args[args.index("--chat-id") + 1]
    assert target in ("oc_Project", "oc_Private")
    assert cursor in (None, "next")
    group = target == "oc_Project"
    msg = {
        "message_id": "om_" + target + ("two" if cursor else "one"),
        "msg_type": "text", "create_time": os.environ["FIXED"], "chat_id": target,
        "sender": {"name": "FeishuFixtureSender"},
        "content": ("FeishuGroupProbe" if group else "FeishuDirectProbe") + ("Two" if cursor else "One"),
    }
    data = {"messages": [msg], "total": 1, "has_more": not cursor, "page_token": "next" if not cursor else ""}
else:
    raise AssertionError("unexpected CLI invocation")
print(json.dumps({"ok": True, "identity": "user", "data": data, "meta": {"private": "DO-NOT-STORE"}}))
