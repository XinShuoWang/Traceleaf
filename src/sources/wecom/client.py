"""Read-only adapter for @wecom/cli. The CLI owns login and all transport."""

import hashlib
import json
import re
import subprocess
import time

from .contacts import label, uid


class Client:
    def __init__(self, run, command):
        self.run, self.command = run, command

    def call(self, *args):
        # Do not include command-line IDs, response bodies or identity context in logs.
        try:
            result = self.run(
                [*self.command, *args],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=120,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise ValueError("企业微信请求超时") from None
        out = result.stdout.decode().strip()
        if args[0] == "auth" and not result.returncode:
            status = out.lower().removeprefix("status: ").strip()
            if status in ("authorized", "unauthorized"):
                return status == "authorized"
        try:
            data = json.loads(out)
        except ValueError:
            data = None
        if (
            result.returncode
            or not isinstance(data, dict)
            or data.get("error")
            or data.get("errcode")
            or args[0] == "auth"
        ):
            err = (data.get("error") or data) if isinstance(data, dict) else {}
            code = (
                err.get("code", err.get("errcode")) if isinstance(err, dict) else None
            )
            where = " ".join(args[:3])
            raise ValueError(
                f"wecom {where} 请求失败，错误码 {code if isinstance(code, int) else '未知'}，请检查网络与授权"
            )
        return data

    def authorized(self):
        return self.call("auth", "show", "--status")

    def search(self, name):
        if not name.strip():
            raise ValueError("请输入姓名")
        data = self.call(
            "contact",
            "users",
            "search",
            "--json",
            json.dumps({"keywords": [name], "search_mode": "list"}, ensure_ascii=False),
        )
        return [
            {
                "userid": uid(x["userid"]),
                "name": label(x.get("name") or ""),
                "departments": x.get("departments"),
            }
            for x in rows(data, "users")
        ]

    def pages(self, kind, begin, end, target=None):
        cmd = ["chat", kind, "list", "--begin-time", begin, "--end-time", end]
        if target is not None:
            cmd += ["--chat-id", uid(target)]
        cursor, seen = None, set()
        while True:
            data = self.call(*cmd, *(["--cursor", cursor] if cursor else []))
            yield rows(data, "chats" if kind == "groups" else "messages")
            more = data.get("has_more")
            if more is not None and type(more) is not bool:
                raise ValueError("企微分页标志异常")
            cursor = data.get("next_cursor")
            if more is False or (more is None and not cursor):
                return
            if not isinstance(cursor, str) or not cursor or cursor in seen:
                raise ValueError("企微分页游标缺失或重复")
            seen.add(cursor)
            time.sleep(0.1)


def rows(data, field):
    count = data.get(field + "_count")
    items = data.get(field, [] if count == 0 else None)
    if not isinstance(items, list) or (count is not None and count != len(items)):
        raise ValueError(f"企业微信 {field} 响应不完整")
    return items


def account_id(info):
    """Use only the authorized human. Never use bot ID, display name or machine."""
    candidates = set()
    for key in (
        "userid",
        "user_id",
        "auth_userid",
        "auth_user_id",
        "authorized_userid",
        "authorized_user_id",
        "real_userid",
        "real_user_id",
        "human_userid",
        "authorizer_userid",
        "owner_userid",
    ):
        val = info.get(key)
        if isinstance(val, str) and val:
            candidates.add(val)
    for key in (
        "user",
        "user_info",
        "auth_user",
        "auth_user_info",
        "authorized_user",
        "authorized_user_info",
        "authorizer",
        "real_user",
        "real_user_info",
        "human",
        "human_user",
        "owner",
    ):
        sub = info.get(key)
        if isinstance(sub, dict):
            val = sub.get("userid") or sub.get("user_id") or sub.get("id")
            if val:
                candidates.add(val)
    # Some versions expose this ID only in the CLI's identity header.
    context = info.get("extra_identity_context")
    if isinstance(context, str):
        found = re.search(
            r"授权真人用户身份[：:]\s*\n(?:名字[：:][^\n]*\n)?\s*ID[：:]\s*([^\s<]+)",
            context,
        )
        if found:
            candidates.add(found[1])
    if len(candidates) != 1:
        raise ValueError(
            "无法唯一识别企微授权用户，未采集。请检查 ./traceleaf wecom identity whoami"
        )
    ident = uid(candidates.pop())
    if ident.startswith("aibt"):
        raise ValueError("企微未返回授权真人用户 ID")
    return hashlib.sha256(b"traceleaf-wecom-user/v1\0" + ident.encode()).hexdigest()
