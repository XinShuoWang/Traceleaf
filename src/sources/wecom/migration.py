"""Legacy WeCom migration. Retire pages only after a successful push."""

import re
from pathlib import Path

from archive.shared import Plan
from archive.validation import safe
from utils.filesystem import digest as fingerprint
from utils.filesystem import encode, files

from . import messages as wecom
from .catalog import CONTACTS
from .layout import BINDING, DAY, check_account, pages


class LegacyMigration:
    def __init__(self, current):
        self.machine = current.machine
        self.local, self.shared = current.paths.local, current.paths.shared
        self.state = current.paths.state
        self.progress = current.paths.data / "progress"
        self.pages = pages(current.paths)
        self.rows = current.rows
        self.changes = current.changes
        self.write = current.changes.write
        self.tmp = current.tmp
        self.book = current.catalogs[CONTACTS]
        self.bindings = current.markers.setdefault(BINDING, {})
        self.plan = Plan(cleanup=self.cleanup)

    def prepare(self, target):
        if target:
            check_account(target)
            self.check_target(target)
            if self.machine not in self.bindings:
                self.plan.extra[f"@state/{self.machine}/{BINDING}"] = encode(target)
                self.bindings[self.machine] = target
        account = self.bindings.get(self.machine)
        if account:
            self.prepare_legacy(account)
        return self.plan

    def check_target(self, account):
        current = self.bindings.get(self.machine)
        if current and current != account:
            raise ValueError("本机的旧企微记录已迁移到另一个账号")
        legacy = self.local / "wecom"
        if (
            not current
            and not (self.state / "wecom.json").exists()
            and not any(
                re.fullmatch(DAY, p.relative_to(legacy).as_posix())
                for p in files(legacy)
            )
        ):
            raise ValueError("本机没有待迁移的 0.4.0 企微归档或进度")

    def prepare_legacy(self, account):
        # Pending files live outside QMD until the remote accepts the migration.
        legacy = self.local / "wecom"
        for page in files(legacy):
            rel = page.relative_to(legacy)
            if not re.fullmatch(DAY, rel.as_posix()):
                continue
            target = safe(self.pages / account / rel)
            staged = self.tmp / ".migration" / rel
            if target.exists():
                self.write(staged, target.read_bytes())
            wecom.merge_day(staged, page, self.write)
            self.plan.pending[f"@wecom/{account}/{rel.as_posix()}"] = (target, staged)
            self.plan.retire.add(f"{self.machine}/wecom/{rel.as_posix()}")
        old = self.state / "wecom.json"
        if old.exists():
            target = safe(self.progress / "wecom" / account / "wecom.json")
            staged = self.tmp / ".migration/wecom.json"
            if target.exists():
                self.write(staged, target.read_bytes())
            wecom.merge_marks(staged, safe(old), self.book, self.write)
            self.plan.pending[f"@wecom/{account}/wecom.json"] = (target, staged)
            self.plan.retire.add(f"@state/{self.machine}/wecom.json")

    def cleanup(self):
        # Retire only v0.4 generated pages after the remote commit succeeds.
        for owner in self.bindings:
            folder = (
                self.local if owner == self.machine else self.shared / owner
            ) / "wecom"
            for p in files(folder):
                if re.fullmatch(DAY, p.relative_to(folder).as_posix()):
                    rel = p.relative_to(folder)
                    self.rows.pop(owner + "/wecom/" + rel.as_posix(), None)
                    self.backup(p, Path(owner) / rel)
        if self.machine in self.bindings and (self.state / "wecom.json").exists():
            self.backup(self.state / "wecom.json", Path(self.machine) / "wecom.json")

    def backup(self, p, rel):
        dest = safe(self.progress / "legacy" / rel)
        if dest.exists() and fingerprint(dest) != fingerprint(p):
            dest = dest.with_name(dest.name + "." + fingerprint(p))
        self.write(dest, safe(p).read_bytes())
        p.unlink()
        self.changes.forget(p)
