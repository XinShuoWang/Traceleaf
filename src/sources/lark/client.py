"""Local Lark CLI transport. Never include raw command output or arguments in job logs."""

import hashlib
import json
import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

CST = timezone(timedelta(hours=8))
SCOPES = (
    "im:chat:read im:message:readonly im:message.group_msg:get_as_user "
    "im:message.p2p_msg:get_as_user im:message.reactions:read"
)


class SessionError(ValueError):
    """An identity or account-wide problem. Stop requesting other chats."""


@dataclass(frozen=True)
class Account:
    app: str = field(repr=False)
    key: str


def identify(status):
    if status.get("brand") != "feishu":
        raise SessionError("仅支持国内版飞书，请检查 ./traceleaf lark config init")
    identities = status.get("identities")
    user = identities.get("user") if isinstance(identities, dict) else None
    if not isinstance(user, dict):
        raise SessionError("飞书登录状态格式异常，请检查 ./traceleaf lark auth status")
    state = user.get("status")
    if state in ("not_configured", "missing") and not user.get("openId"):
        return None
    app, uid = status.get("appId"), user.get("openId")
    if (
        user.get("available") is not True
        or state not in ("ready", "needs_refresh")
        or user.get("verified") is False
        or not isinstance(app, str) or not re.fullmatch(r"cli_[A-Za-z0-9_-]+", app)
        or not isinstance(uid, str) or not re.fullmatch(r"ou_[A-Za-z0-9_-]+", uid)
    ):
        raise SessionError("无法确认飞书用户身份，请执行 ./traceleaf lark login")
    key = hashlib.sha256(f"feishu\0{app}\0{uid}".encode()).hexdigest()[:32]
    return Account(app, key)


def failure(where, result):
    # The CLI may include personal data, URLs or login hints even in JSON errors.
    for raw in (result.stderr, result.stdout):
        try:
            err = json.loads(raw)["error"]
        except (ValueError, KeyError, TypeError):
            continue
        if isinstance(err, dict):
            code = err.get("code")
            suffix = f"（{code}）" if type(code) is int else ""
            if (
                code in (99991672, 99991679)
                or err.get("type") in ("auth", "authentication", "config")
                or err.get("subtype") in (
                    "missing_scope", "user_unauthorized", "app_scope_not_applied",
                    "token_scope_insufficient", "app_unavailable", "app_disabled", "token_expired",
                )
            ):
                raise SessionError(f"飞书授权失败{suffix}，请检查应用权限并执行 ./traceleaf lark login")
            if err.get("type") == "rate_limit" or code in (429, 99991400):
                raise SessionError("飞书接口限流，本轮停止，稍后重试")
            raise ValueError(f"飞书 {where} 请求失败{suffix}")
    raise ValueError(f"飞书 {where} 调用失败，请检查网络、应用权限和 ./traceleaf lark auth status")


def iso(ts):
    return datetime.fromtimestamp(ts, CST).isoformat()


class Client:
    def __init__(self, ctx):
        self.run = ctx.run
        self.binary = ctx.paths.tools / "lark/lark-cli"
        folder = ctx.paths.private / ".lark-cli"
        self.config = folder / "config.json"
        # Keep the project independent of global profiles and environment credentials.
        self.env = {
            k: v for k, v in ctx.env.items()
            if not k.startswith(("LARK_", "LARKSUITE_", "FEISHU_", "OPENCLAW_", "HERMES_"))
        }
        self.env.update(
            LARKSUITE_CLI_CONFIG_DIR=str(folder),
            LARKSUITE_CLI_NO_UPDATE_NOTIFIER="1",
            LARKSUITE_CLI_NO_SKILLS_NOTIFIER="1",
            TZ="Asia/Shanghai",
        )

    def _request(self, where, args):
        try:
            result = self.run(
                [self.binary, *args], env=self.env, capture_output=True,
                stdin=subprocess.DEVNULL, check=False, timeout=120,
            )
        except subprocess.TimeoutExpired:
            raise ValueError(f"飞书 {where} 请求超时") from None
        try:
            obj = json.loads(result.stdout)
        except ValueError:
            obj = None
        if result.returncode or not isinstance(obj, dict) or obj.get("ok") is False:
            failure(where, result)
        return obj

    def account(self):
        if not self.config.is_file():
            return None
        if not self.binary.is_file():
            raise SessionError("缺少飞书 CLI，请执行 ./traceleaf lark install")
        return identify(self._request("auth status", ["auth", "status", "--json"]))

    def confirm(self, account):
        try:
            current = self.account()
        except (OSError, ValueError):
            raise SessionError("无法复核飞书登录状态，本轮停止") from None
        if account != current:
            raise SessionError("采集期间飞书账号发生变化，本轮停止")

    def _pages(self, account, command, key, size, *options):
        args = [
            "--profile", account.app, "im", command, "--as", "user",
            "--format", "json", "--page-size", str(size), *options,
        ]
        seen = set()
        cursor = None
        while True:
            opts = ["--page-token", cursor] if cursor else []
            obj = self._request(command, [*args, *opts])
            if obj.get("identity") != "user":
                raise SessionError("飞书接口未使用用户身份，停止采集")
            data = obj.get("data")
            if obj.get("ok") is not True or not isinstance(data, dict):
                raise ValueError("飞书响应格式异常")
            items, more = data.get(key), data.get("has_more")
            if items is None and key == "chats" and key in data and more is False:
                items = []  # the CLI may encode an empty Go slice as null
            if (
                not isinstance(items, list) or not all(isinstance(i, dict) for i in items)
                or type(more) is not bool
                or (key == "messages" and data.get("total", len(items)) != len(items))
            ):
                raise ValueError("飞书分页数据不完整")
            yield from items
            if not more:
                return
            cursor = data.get("page_token")
            if not isinstance(cursor, str) or not cursor.strip() or cursor in seen or "\0" in cursor:
                raise ValueError("飞书分页游标缺失或重复")
            seen.add(cursor)

    def chats(self, account):
        return self._pages(
            account, "+chat-list", "chats", 100, "--types", "p2p,group", "--sort", "active_time"
        )

    def history(self, account, chat, start, end):
        return self._pages(
            account, "+chat-messages-list", "messages", 50, "--no-reactions",
            "--chat-id", chat, "--start", iso(start), "--end", iso(end), "--order", "asc",
        )

    def replies(self, account, thread):
        if not isinstance(thread, str) or not re.fullmatch(r"omt?_[A-Za-z0-9_-]+", thread):
            raise ValueError("飞书话题标识异常")
        return self._pages(
            account, "+threads-messages-list", "messages", 50, "--no-reactions",
            "--thread", thread, "--order", "asc",
        )
