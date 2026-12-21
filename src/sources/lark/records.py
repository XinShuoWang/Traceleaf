"""Shared Feishu pages and per-conversation watermarks, isolated by app and user."""

import json
import re
from datetime import date

from archive.records import PageWriter
from archive.shared import Plan
from archive.validation import safe
from utils.filesystem import encode, files

from . import messages

FOLDER = "@lark"
STATE = "lark.json"
KEY = r"[0-9a-f]{32}"
PAGE = re.compile(rf"({KEY})/(group|p2p)/{KEY}/([0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})\.md")


def check_marks(value):
    if not isinstance(value, dict) or any(
        not isinstance(k, str) or not re.fullmatch(KEY, k)
        or type(v) is not int or not 0 < v < 253402272000
        for k, v in value.items()
    ):
        raise ValueError("飞书会话进度无效")


def marks(data):
    value = json.loads(data)
    check_marks(value)
    return value


def page_parts(rel):
    match = PAGE.fullmatch(rel)
    if not match:
        raise ValueError("飞书日报路径无效")
    day = match[3]
    date.fromisoformat(day)
    return day, match[2]


def progress(paths):
    return safe(paths.data / "progress/lark")


def combine(dst, incoming, day, kind, write):
    merged = incoming
    if dst.exists():
        previous = dst.read_bytes()
        merged = messages.merge(previous, incoming, day, kind)
        if merged == previous:
            return False
    write(dst, merged)
    return True


class DailyArchive(PageWriter):
    def append_day(self, kind, stream, day, name, batch):
        rel = f"{kind}/{stream}/{day}.md"
        page_parts(f"{self._root.name}/{rel}")
        content = messages.render(day, kind, name, batch)
        return combine(safe(self._root / rel), content, day, kind, self._write)


class AccountWriter:
    def __init__(self, paths, write):
        self._pages = safe(paths.shared / FOLDER)
        self._progress = progress(paths)
        self._write = write

    def for_account(self, account):
        if not isinstance(account, str) or not re.fullmatch(KEY, account):
            raise ValueError("飞书账号标识异常")
        return DailyArchive(
            self._pages / account, self._progress / account / STATE, check_marks, self._write
        )


class LarkRecords:
    folder = FOLDER

    def register(self, rules):
        rules.namespace(self.folder, self, hourly=True)

    def writer(self, paths, changes, catalogs):
        return AccountWriter(paths, changes.write)

    def validate(self, rel, data):
        if re.fullmatch(rf"{KEY}/lark\.json", rel):
            marks(data)
        else:
            messages.parse(data, *page_parts(rel))

    def split_hours(self, rel, body):
        if rel.endswith(".json"):
            self.validate(rel, body)
            return None
        return messages.split_hours(body, *page_parts(rel))

    def join_hours(self, rel, parts):
        return messages.join_hours(parts, *page_parts(rel))

    def destination(self, paths, rel):
        if re.fullmatch(rf"{KEY}/lark\.json", rel):
            return safe(progress(paths) / rel)
        page_parts(rel)
        return safe(paths.shared / self.folder / rel)

    def merge(self, current, rel, incoming):
        dst = self.destination(current.paths, rel)
        write = current.changes.write
        if rel.endswith(".json"):
            union = marks(dst.read_bytes()) if dst.exists() else {}
            for key, until in marks(incoming.read_bytes()).items():
                union[key] = max(union.get(key, 0), until)
            write(dst, encode(union))
        else:
            combine(dst, incoming.read_bytes(), *page_parts(rel), write)

    def plan(self, current):
        return Plan()

    def records(self, current, plan):
        root = current.paths.shared / self.folder
        for path in current.changes.changed_pages(root):
            yield path.relative_to(current.paths.shared).as_posix(), path
        folder = progress(current.paths)
        for path in files(folder):
            rel = path.relative_to(folder).as_posix()
            if re.fullmatch(rf"{KEY}/lark\.json", rel):
                yield f"{self.folder}/{rel}", path
