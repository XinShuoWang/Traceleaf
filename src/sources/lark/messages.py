"""Feishu's rendered CLI messages and canonical, mergeable Markdown pages."""

import html
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

CHINA = timezone(timedelta(hours=8))
TITLES = {"group": "群聊", "p2p": "单聊"}
RECALLED = "[已撤回]"
# Indented code within a blockquote keeps chat Markdown, links and HTML literal.
QUOTE = ">     "
ATOM = r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,255}"
HEADING = re.compile(
    r"## (?P<clock>[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{3})?) · (?P<sender>.+)"
    rf" <!-- (?P<id>{ATOM}) (?P<type>{ATOM}) (?P<thread>{ATOM}|-) "
    r"(?P<revision>-1|[0-9]{1,14}) -->"
)


@dataclass(frozen=True)
class Message:
    message_id: str
    created_ms: int
    sender: str
    content: str
    msg_type: str
    thread_id: str
    revision: int  # -1 recalled, 0 original, 1 undated edit, else Unix milliseconds

    @property
    def created(self):
        return self.created_ms // 1000


def _millis(value):
    try:
        if type(value) is int or (isinstance(value, str) and value.isdecimal()):
            n = int(value)
            return n if n >= 10**12 else n * 1000
        if isinstance(value, str) and len(value) >= 16:
            instant = datetime.fromisoformat(value)
            if instant.tzinfo is None:
                instant = instant.replace(tzinfo=CHINA)
            # Truncate finer timestamps so a late reply never crosses midnight.
            return int(instant.timestamp()) * 1000 + instant.microsecond // 1000
    except (ValueError, OverflowError, OSError):
        pass
    raise ValueError("飞书时间格式异常")


def _local(ms):
    if not 0 < ms < 10**13:
        raise ValueError("飞书时间超出范围")
    return datetime.fromtimestamp(ms // 1000, CHINA)


def _label(value):
    if not isinstance(value, str):
        raise ValueError("飞书名称格式异常")
    text = "".join(c for c in value if c.isprintable() or c.isspace() or c == "\u200d")
    return " ".join(text.split())


def _escaped(value):
    text = html.escape(_label(value), quote=False)
    return text.replace("[", "&#91;").replace("]", "&#93;")


def _body(value):
    if not isinstance(value, str):
        raise ValueError("飞书消息正文格式异常")
    # Normalize line breaks, preserve blank lines, and remove terminal controls.
    text = re.sub(r"\r\n?|[\u0085\u2028\u2029]", "\n", value)
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", text)


def _atom(value):
    if not isinstance(value, str) or not re.fullmatch(ATOM, value):
        raise ValueError("飞书消息标识格式异常")
    return value


def normalize(item):
    """Accept only the message fields needed to read, attribute and merge a hit."""
    if not isinstance(item, dict) or any(
        not isinstance(item.get(k, False), bool) for k in ("deleted", "updated")
    ):
        raise ValueError("飞书消息格式异常")
    created = _millis(item.get("create_time"))
    day = _local(created).date().isoformat()
    msg_type = _atom(item.get("msg_type", "text"))
    sender = item.get("sender") or {}
    if not isinstance(sender, dict):
        raise ValueError("飞书发送人格式异常")
    name = _label(sender.get("name") or sender.get("id") or "") or "未知发送人"
    revision = 0
    if item.get("deleted"):
        revision, text = -1, RECALLED
    else:
        if item.get("update_time"):
            revision = _millis(item["update_time"])
            _local(revision)
        elif item.get("updated"):
            # Local observation times would make identical overlapping batches
            # churn and let a delayed replay overwrite a dated server edit.
            revision = 1
        text = item.get("content")
        if msg_type != "text" and text in (None, ""):
            text = f"[{msg_type}]"
        text = _body(text)
    thread = item.get("thread_id") or ""
    return day, Message(
        _atom(item.get("message_id")), created, name, text, msg_type,
        _atom(thread) if thread else "", revision,
    )


def _prefer(a, b):
    if a.created_ms != b.created_ms:
        raise ValueError("同一飞书消息出现不同发送时间")
    # Max under a total order converges for any grouping of host merges, even
    # when an edit restores exactly the text of an older revision.
    return max(
        (a, b),
        key=lambda m: (
            m.revision == -1, m.revision, m.content, m.thread_id, m.sender, m.msg_type,
        ),
    )


def _title(day, kind):
    if kind not in TITLES or date.fromisoformat(day).isoformat() != day:
        raise ValueError("飞书会话路径异常")
    return f"# 飞书 · {TITLES[kind]} · "


def render(day, kind, name, batch):
    """Canonical ordering and one entry per ID, including on overlapping pages."""
    title = _title(day, kind)
    unique = {}
    for msg in batch:
        prior = unique.get(msg.message_id)
        unique[msg.message_id] = _prefer(prior, msg) if prior else msg
    if not unique:
        raise ValueError("飞书归档页为空")
    chunks = [f"{title}{_escaped(name) or '未命名'} · {day}\n\n"]
    for msg in sorted(unique.values(), key=lambda m: (m.created_ms, m.message_id)):
        dt = _local(msg.created_ms)
        if dt.date().isoformat() != day:
            raise ValueError("飞书消息日期不符")
        clock = dt.strftime("%H:%M:%S")
        if msg.created_ms % 1000:
            clock += f".{msg.created_ms % 1000:03d}"
        chunks.append(
            f"## {clock} · {_escaped(msg.sender)} <!-- {msg.message_id} "
            f"{msg.msg_type} {msg.thread_id or '-'} {msg.revision} -->\n"
        )
        chunks.extend(QUOTE + line + "\n" for line in msg.content.split("\n"))
        chunks.append("\n")
    return "".join(chunks).encode()


def parse(data, day, kind):
    """Reject malformed, noncanonical or misplaced pages before merging."""
    prefix, suffix = _title(day, kind), " · " + day
    header, *blocks = data.decode().split("\n\n")
    if not header.startswith(prefix) or not header.endswith(suffix) or not blocks or blocks[-1]:
        raise ValueError("飞书归档页标题或分隔符异常")
    name = html.unescape(header[len(prefix) : -len(suffix)])
    batch = []
    for block in blocks[:-1]:
        heading, *lines = block.split("\n")
        h = HEADING.fullmatch(heading)
        if not h or not lines or not all(line.startswith(QUOTE) for line in lines):
            raise ValueError("飞书消息归档格式异常")
        revision = int(h["revision"])
        if revision > 1:
            _local(revision)
        text = _body("\n".join(line[len(QUOTE) :] for line in lines))
        if revision == -1 and text != RECALLED:
            raise ValueError("飞书撤回标记与内容不符")
        batch.append(Message(
            h["id"], _millis(day + "T" + h["clock"]), html.unescape(h["sender"]),
            text, h["type"], "" if h["thread"] == "-" else h["thread"], revision,
        ))
    if render(day, kind, name, batch) != data:
        raise ValueError("飞书归档页有重复消息或格式异常")
    return name, batch


def merge(left, right, day, kind):
    a, first = parse(left, day, kind)
    b, second = parse(right, day, kind)
    # A renamed chat can have two titles. Prefer a real name, then use a
    # stable tie-breaker so the two hosts publish the same bytes.
    name = max((a, b), key=lambda s: (s != "未命名", s))
    return render(day, kind, name, first + second)


def _hour(message):
    return _local(message.created_ms).strftime("%Y/%m/%d/%H")


def split_hours(data, day, kind):
    """Partition by creation time, even if an edit or recall happened later."""
    name, batch = parse(data, day, kind)
    groups = defaultdict(list)
    for message in batch:
        groups[_hour(message)].append(message)
    return {hour: render(day, kind, name, rows) for hour, rows in groups.items()}


def join_hours(parts, day, kind):
    """A delta may contain just one or more changed hours of a daily page."""
    if not parts:
        raise ValueError("飞书小时归档为空")
    title, batch = None, []
    for hour, data in parts.items():
        name, rows = parse(data, day, kind)
        if any(_hour(message) != hour for message in rows):
            raise ValueError("飞书消息与小时目录不符")
        if title is not None and title != name:
            raise ValueError("飞书小时归档标题不一致")
        title = name
        batch.extend(rows)
    return render(day, kind, title, batch)
