"""Portable encrypted inventory. Backend tokens never enter the remote payload."""

import json
import re
from dataclasses import dataclass
from uuid import uuid4

from .paths import record_id

ID = re.compile("[0-9a-f]{32}")
DIGEST = re.compile("[0-9a-f]{64}")


def _unique(items):
    result = dict(items)
    if len(items) != len(result):
        raise ValueError("清单字段重复")
    return result


@dataclass(frozen=True)
class Current:
    token: str
    archive: str
    nonce: str
    entries: dict[bytes, str]
    receipts: dict[str, str]

    @classmethod
    def empty(cls):
        return cls("", uuid4().hex, uuid4().hex, {}, {})

    def payload(self):
        return {
            "format": 1,
            "archive": self.archive,
            "nonce": self.nonce,
            "entries": {k.decode("ascii"): v for k, v in self.entries.items()},
            "receipts": self.receipts,
        }

    @classmethod
    def parse(cls, token, data):
        try:
            if (
                set(data) != {"format", "archive", "nonce", "entries", "receipts"}
                or data["format"] != 1
            ):
                raise ValueError("不支持的快照格式")
            receipts = data["receipts"]
            if not all(
                ID.fullmatch(x)
                for x in (data["archive"], data["nonce"], *receipts.keys(), *receipts.values())
            ):
                raise ValueError("快照标识无效")
            entries = {}
            seen = set()
            for name, digest in data["entries"].items():
                raw = name.encode("ascii")
                leaf = record_id(raw)
                if b"/" not in raw or leaf in seen or not DIGEST.fullmatch(digest):
                    raise ValueError("快照记录无效")
                entries[raw] = digest
                seen.add(leaf)
            return cls(token, data["archive"], data["nonce"], entries, receipts)
        except (KeyError, TypeError, AttributeError, UnicodeError) as exc:
            raise ValueError("快照清单格式异常") from exc

    @classmethod
    def open(cls, value, vault):
        data = json.loads(vault.open_inventory(value.data), object_pairs_hook=_unique)
        return cls.parse(value.token, data)
