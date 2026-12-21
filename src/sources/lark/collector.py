"""Pull complete time windows per conversation. The writer owns disk and merge policy."""

import hashlib
import re
import time
from collections import defaultdict

from .client import SessionError
from .messages import normalize

WEEK = 7 * 86400
OVERLAP = 300


def conversations(rows):
    seen = {}
    for row in rows:
        if row.get("chat_status") == "dissolved":
            continue
        target, mode = row.get("chat_id"), row.get("chat_mode")
        name = row.get("name") or ""
        if (
            not isinstance(target, str) or not re.fullmatch(r"oc_[A-Za-z0-9_-]+", target)
            or mode not in ("p2p", "group", "topic") or not isinstance(name, str)
        ):
            raise ValueError("飞书会话标识、类型或名称异常")
        kind = "p2p" if mode == "p2p" else "group"
        if target in seen and seen[target][0] != kind:
            raise ValueError("飞书会话类型不一致")
        seen[target] = kind, name
    for target, (kind, name) in seen.items():
        stream = hashlib.sha256(target.encode()).hexdigest()[:32]
        yield stream, target, kind, name


def expanded(api, account, rows):
    """Fetch a complete thread if the automatic inline expansion was capped."""
    fetched = set()
    for item in rows:
        yield item
        tid = item.get("thread_id")
        replies = item.get("thread_replies", [])
        if replies is None:
            replies = []
        if item.get("thread_has_more") or item.get("thread_replies_error"):
            if not tid:
                raise ValueError("飞书话题缺少标识")
            if tid in fetched:
                continue
            fetched.add(tid)
            replies = api.replies(account, tid)
        elif not isinstance(replies, list):
            raise ValueError("飞书话题回复格式异常")
        for reply in replies:
            if not isinstance(reply, dict):
                raise ValueError("飞书话题回复无效")
            yield {**reply, "thread_id": reply.get("thread_id") or tid}


def window(api, account, target, start, end):
    days = defaultdict(list)
    rows = api.history(account, target, start, end)
    for item in expanded(api, account, rows):
        if item.get("chat_id") and item["chat_id"] != target:
            raise ValueError("飞书消息所属会话不一致")
        day, message = normalize(item)
        # Inline replies need not respect the time filter of the root message.
        if start <= message.created < end:
            days[day].append(message)
    return days


class LarkSource:
    def __init__(self, api):
        self.api = api

    def available(self):
        return self.api.account() is not None

    def collect(self, writer):
        account = self.api.account()
        if account is None:
            raise SessionError("飞书用户已退出，请重新登录")
        sink = writer.for_account(account.key)
        marks = sink.load_checkpoint()
        end = int(time.time())
        # Finish discovery before processing chats so activity cannot shuffle cursors
        # while we spend time reading history.
        # If a busy account is throttled, start next time with the least recent
        # checkpoints. Keep active-time order for equally up-to-date chats.
        chats = sorted(
            conversations(self.api.chats(account)), key=lambda chat: marks.get(chat[0], 0)
        )
        problems, changed = [], 0
        try:
            for stream, target, kind, name in chats:
                last = marks.get(stream)
                start = last - OVERLAP if last else end - WEEK
                try:
                    if last and last > end:
                        raise ValueError("飞书进度晚于本机时间，请核对时钟")
                    while start < end:
                        until = min(start + WEEK, end)
                        days = window(self.api, account, target, start, until)
                        if days:
                            self.api.confirm(account)
                        for day, batch in days.items():
                            changed += sink.append_day(kind, stream, day, name, batch)
                        marks[stream] = until
                        # Overlap internal boundaries too, even for exclusive APIs.
                        if until == end:
                            break
                        start = until - OVERLAP
                except SessionError:
                    raise
                except (OSError, ValueError, TypeError) as exc:
                    reason = str(exc) if type(exc) is ValueError else "消息格式或写入异常"
                    problems.append(f"{stream[:8]} {reason}")
        finally:
            # Do not persist even empty-range progress if the local account switched.
            self.api.confirm(account)
            if marks:
                sink.save_checkpoint(marks)
        print(f"飞书检查 {len(chats)} 个会话，更新 {changed} 份日报")
        if problems:
            raise ValueError(
                f"飞书有 {len(problems)} 个会话未完成，下轮重试 " + " / ".join(problems[:3])
            )
