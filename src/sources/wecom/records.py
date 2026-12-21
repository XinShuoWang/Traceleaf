"""Account layouts, merge semantics and legacy migration live with the source."""

import json
import re

from archive.records import PageWriter, json_object
from archive.shared import Plan
from archive.validation import safe
from utils.filesystem import files

from . import messages
from .catalog import CONTACTS, ContactCatalog
from .layout import ACCOUNT, BINDING, DAY, PAGES, STATE, check_account, pages, progress
from .migration import LegacyMigration


class DailyArchive(PageWriter):
    def append_day(self, kind, stream, day, title, batch):
        rel = f"{kind}/{stream}/{day}.md"
        if not re.fullmatch(DAY, rel):
            raise ValueError("企微写入路径异常")
        return messages.combine(safe(self._root / rel), title, batch, self._write)


class AccountWriter:
    def __init__(self, paths, book, write):
        self._pages, self._progress = pages(paths), progress(paths)
        self.book, self._write = book, write

    def for_account(self, account):
        check_account(account)
        return DailyArchive(
            self._pages / account, self._progress / account / STATE,
            json_object, self._write,
        )


class WeComRecords:
    folder = PAGES

    def __init__(self, book_path):
        self.contacts = ContactCatalog(book_path)
        self.migration_target = None

    def register(self, rules):
        rules.checkpoint(STATE)
        rules.checkpoint(BINDING, check_account, marker=True)
        rules.namespace(PAGES, self, hourly=True)
        rules.namespace(CONTACTS, self.contacts, catalog=True)

    def writer(self, paths, changes, catalogs):
        if (paths.state / STATE).exists() or any(
            any(files(paths.local / "wecom" / d)) for d in ("direct", "group")
        ):
            raise ValueError("本机有未绑定账号的旧企微归档。确认原账号后执行 ./traceleaf migrate-wecom")
        # Only an available collector needs local contacts. Never replace a broken
        # cache with an empty book, which could drop valid subscription progress.
        book = self.contacts.load() if catalogs is None else catalogs[CONTACTS]
        return AccountWriter(paths, book, changes.write)

    def validate(self, rel, data):
        if not re.fullmatch(rf"{ACCOUNT}/(wecom\.json|{DAY})", rel):
            raise ValueError("企微归档路径异常")
        if rel.endswith(".json") and not isinstance(json.loads(data), dict):
            raise ValueError("企微进度无效")

    def split_hours(self, rel, body):
        self.validate(rel, body)
        if rel.endswith(".json"):
            return None
        return messages.split_hours(body, *self._day(rel))

    def join_hours(self, rel, parts):
        return messages.join_hours(parts, *self._day(rel))

    @staticmethod
    def _day(rel):
        if not re.fullmatch(rf"{ACCOUNT}/{DAY}", rel):
            raise ValueError("企微日报路径异常")
        _, kind, _, filename = rel.split("/")
        return filename.removesuffix(".md"), kind

    def destination(self, paths, rel):
        directory = progress(paths) if rel.endswith(".json") else pages(paths)
        return safe(directory / rel)

    def merge(self, current, rel, incoming):
        dst = self.destination(current.paths, rel)
        if rel.endswith(".json"):
            messages.merge_marks(
                dst, incoming, current.catalogs[CONTACTS], current.changes.write
            )
        else:
            messages.merge_day(dst, incoming, current.changes.write, remote=True)

    def plan(self, current):
        if not self.migration_target and not current.markers.get(BINDING):
            return Plan()
        return LegacyMigration(current).prepare(self.migration_target)

    def records(self, current, plan):
        changes = current.changes
        root = pages(current.paths)
        for page in changes.changed_pages(root):
            path = PAGES + "/" + page.relative_to(root).as_posix()
            if path not in plan.pending:
                yield path, page
        book = current.catalogs[CONTACTS]
        changed = book != current.previous.get(CONTACTS)
        folder = progress(current.paths)
        for p in files(folder):
            if (
                p.name != STATE
                or p.parent.parent != folder
                or not re.fullmatch(ACCOUNT, p.parent.name)
            ):
                continue
            path = PAGES + "/" + p.relative_to(folder).as_posix()
            if path not in plan.pending:
                previous = current.rows.get(path)
                if changed or not previous or changes.fingerprint(p) != previous[0]:
                    messages.merge_marks(p, None, book, changes.write)
                yield path, p
