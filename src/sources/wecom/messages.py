import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime

from utils.filesystem import encode

from .contacts import label

FMT = "%Y-%m-%d %H:%M:%S"


def content(m):
    kind = m.get("msg_type")
    if kind == "text":
        return m["text"]["content"]
    if kind == "mixed":
        return "".join(content(x) for x in m["mixed"]["items"])
    if kind == "file":
        return "[文件] " + (m.get("file") or {}).get("file_name", "")
    return {"image": "[图片]", "voice": "[语音]", "video": "[视频]"}.get(
        kind, "[其他消息]"
    )


def block(m):
    sender = label(m.get("user_name") or "匿名成员")
    body = content(m).replace("\x00", "").splitlines() or [""]
    lines = "\n".join("> " + line for line in body)
    return f"## {m['send_time'][11:]} · {sender}\n\n{lines}\n\n"


def combine(dst, title, incoming, write, base_page=None):
    # Generated message lines are blockquoted, so only our own headings can match.
    # Match multiplicities, not sets: identical messages in the same second are valid.
    old = []
    base = base_page or dst
    if base.exists():
        old = re.split(r"(?m)(?=^## \d\d:\d\d:\d\d · )", base.read_text())[1:]
        if not old:
            raise ValueError("已有企微归档格式异常，停止覆盖")
    matches = Counter(old)
    merged = list(old)
    for msg in incoming:
        if matches[msg]:
            matches[msg] -= 1
        else:
            merged.append(msg)
    merged.sort(key=lambda s: s[3:11])
    if base_page is not None or len(merged) != len(old):
        write(dst, ("# " + title + "\n\n" + "".join(merged)).encode())
    return len(merged) - len(old)


def stream_id(kind, target):
    return hashlib.sha256((kind + "/" + target).encode()).hexdigest()[:32]


def archive(client, sink, kind, target, name, begin, end):
    # Collect every page before touching disk. Pages arrive newest first,
    # while individual messages within a page are oldest first.
    pages = list(client.pages("messages", begin, end, target))
    days = defaultdict(list)
    for page in reversed(pages):
        for m in page:
            stamp = m["send_time"]
            if (
                datetime.strptime(stamp, FMT).strftime(FMT) != stamp
                or not begin <= stamp <= end
            ):
                raise ValueError("企微消息时间不在请求范围")
            if not name and m.get("userid") == target and m.get("user_name"):
                name = label(m["user_name"])
            days[stamp[:10]].append(block(m))
    added = 0
    scope = "群聊" if kind == "group" else "单聊"
    stream = stream_id(kind, target)
    for day, batch in days.items():
        title = f"企业微信 · {scope} · {name or '未命名'} · {day}"
        added += sink.append_day(kind, stream, day, title, batch)
    return added


def merge_day(dst, source, write, *, remote=False):
    """Merge a concurrent or legacy daily page with the same multiplicity rule."""
    if not dst.exists():
        write(dst, source.read_bytes())
        return
    if dst.read_bytes() == source.read_bytes():
        return
    # Prefer the remote header and remote tie order on sync. Otherwise two
    # equal sets of events could be re-published indefinitely in different orders.
    base, extra = (source, dst) if remote else (dst, source)
    parts = re.split(r"(?m)(?=^## \d\d:\d\d:\d\d · )", extra.read_text())
    if len(parts) < 2 or not base.read_text().startswith("# "):
        raise ValueError("企微归档格式异常，无法合并")
    combine(dst, base.read_text().splitlines()[0][2:], parts[1:], write, base_page=base)


def merge_marks(dst, incoming, book, write):
    """Never carry progress across re-subscriptions. Advance only matching streams."""
    generations = {
        stream_id("direct", user): item["generation"] for user, item in book.items()
    }
    generations["groups"] = "groups"
    result = {}
    for path in [dst, incoming]:
        if path is None or not path.exists():
            continue
        for stream, item in json.loads(path.read_bytes()).items():
            if stream not in generations or item["generation"] != generations[stream]:
                continue
            until = item["until"]
            datetime.strptime(until, FMT)
            if until > result.get(stream, {}).get("until", ""):
                result[stream] = {"generation": item["generation"], "until": until}
    write(dst, encode(result))


def _group_hours(data, day, kind):
    """Retain each quoted block verbatim, including identical same-second messages."""
    date.fromisoformat(day)
    page = data.decode()
    if re.search(r"[\x00\r\v\f\x1c-\x1e\x85\u2028\u2029]", page):
        raise ValueError("企微日报含非法换行或空字符")
    title, *blocks = page.split("\n\n")
    if not re.fullmatch(r"# [^\r\n]+", title) or not blocks or blocks[-1]:
        raise ValueError("企微日报标题或分隔符异常")
    # Older migrated pages can have a free-form title with no date.
    if title.startswith("# 企业微信 · "):
        scope = "群聊" if kind == "group" else "单聊"
        if not title.startswith(f"# 企业微信 · {scope} · ") or not title.endswith(" · " + day):
            raise ValueError("企微日报与日期或会话类型不符")
    blocks.pop()  # terminal blank line after the last quoted message
    if not blocks or len(blocks) % 2:
        raise ValueError("企微日报消息不完整")
    groups = defaultdict(list)
    previous = ""
    for heading, text in zip(blocks[::2], blocks[1::2]):
        if not re.fullmatch(r"## (?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9] · [^\r\n]*", heading):
            raise ValueError("企微消息标题或发送时间无效")
        if any(not line.startswith("> ") for line in text.split("\n")):
            raise ValueError("企微消息引用格式异常")
        clock = heading[3:11]
        if clock < previous:
            raise ValueError("企微消息未按发送时间排序")
        previous = clock
        hour = day.replace("-", "/") + "/" + clock[:2]
        groups[hour].append(f"{heading}\n\n{text}\n\n")
    return title, groups


def split_hours(data, day, kind):
    title, groups = _group_hours(data, day, kind)
    return {
        hour: (title + "\n\n" + "".join(rows)).encode()
        for hour, rows in groups.items()
    }


def join_hours(parts, day, kind):
    if not parts:
        raise ValueError("企微小时归档为空")
    title, groups = None, {}
    for hour, data in parts.items():
        name, rows = _group_hours(data, day, kind)
        if len(rows) != 1 or hour not in rows:
            raise ValueError("企微消息与小时目录不符")
        if title is not None and title != name:
            raise ValueError("企微小时归档标题不一致")
        title = name
        groups[hour] = "".join(rows[hour])
    return (title + "\n\n" + "".join(groups[h] for h in sorted(groups))).encode()
