"""At most one outstanding conditional write per installation, across all commands."""

import hashlib
import hmac
import json
from uuid import uuid4

from archive.validation import safe
from storage.base import Conflict
from utils.filesystem import encode, stamp


class Pending:
    def __init__(self, snapshot, vault, repository):
        self.snap = snapshot
        self.repo = repository
        self.key = vault.names
        self.path = safe(snapshot.progress / "pending.v2")

    def _sign(self, data):
        return hmac.digest(self.key, b"traceleaf/pending-v2\0" + data, "sha256")

    def _baseline(self, rows):
        path = safe(self.snap.base)
        return {
            "machine": self.snap.machine,
            "stamp": stamp(path) if path.exists() else None,
            "digest": hashlib.sha256(encode(rows)).hexdigest(),
        }

    def prepare(self, current, kind, intent=None):
        if self.path.exists():
            raise ValueError("有未确认的写入，请先同步")
        operation = uuid4().hex
        row = dict(
            archive=current.archive,
            writer=self.repo.binding.writer,
            kind=kind,
            id=operation,
            expected=current.token,
            intent=intent,
        )
        if kind == "archive":
            old, new = self.snap.old, self.snap.next_base
            delta = {k: v for k, v in new.items() if old.get(k) != v}
            delta.update(dict.fromkeys(old.keys() - new.keys()))
            row.update(base=self._baseline(old), delta=delta)
        raw = encode(row)
        self.snap.changes.write(self.path, self._sign(raw) + raw)
        return operation

    def read(self):
        raw = self.path.read_bytes()
        if not hmac.compare_digest(raw[:32], self._sign(raw[32:])):
            raise ValueError("待确认写入认证失败")
        row = json.loads(raw[32:])
        binding = self.repo.binding
        if row["writer"] != binding.writer or row["archive"] != binding.archive:
            raise ValueError("待确认写入与当前归档不匹配")
        return row

    def recover(self, current):
        # Only after complete verification. Never assume a timeout means failure.
        row = self.read()
        accepted = current.receipts.get(row["writer"]) == row["id"]
        if not accepted and row["expected"] == current.token:
            self.repo.invalidate(current)
            self.clear()
            raise Conflict("已终止过期写入，请重新读取")
        if accepted and row["kind"] == "archive":
            if row["base"]["machine"] != self.snap.machine:
                raise ValueError("请先用原 machine 完成上次同步")
            path = safe(self.snap.base)
            rows = json.loads(path.read_bytes()) if path.exists() else {}
            if row["base"] == self._baseline(rows):
                for key, value in row["delta"].items():
                    if value is None:
                        rows.pop(key, None)
                    else:
                        rows[key] = value
                self.snap.changes.write(path, encode(rows))
        self.clear()
        return row if accepted else None

    def clear(self):
        self.path.unlink(missing_ok=True)
