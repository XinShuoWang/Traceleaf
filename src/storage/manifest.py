"""Disposable authenticated local inventory, saved only after archive finalization."""

import hmac
import json
from .current import Current

from utils.filesystem import stamp


def signature(key, raw):
    return hmac.digest(key, b"traceleaf/local-manifest-v3\0" + raw, "sha256")


class Manifest:
    def __init__(self, snapshot, vault):
        self.snap = snapshot
        self.key = vault.names
        self.path = snapshot.progress / "applied.v3"
        rules = snapshot.rules
        self.schema = [
            sorted(d)
            for d in (
                rules.checkpoints,
                rules.markers,
                rules.shared,
                rules.catalogs,
                rules.hourly,
            )
        ]
        self.current = None
        self.rows = {}
        self.catalogs = {}
        self.markers = {}
        self.parts = {}

    def load(self):
        if not self.path.is_file() or not self.snap.base.exists():
            return
        try:
            raw = self.path.read_bytes()
            if not hmac.compare_digest(raw[:32], signature(self.key, raw[32:])):
                return
            data = json.loads(raw[32:])
            if not isinstance(data, dict) or data.get("declarations") != self.schema:
                return
            rows, catalogs, markers = data["rows"], data["catalogs"], data["markers"]
            parts = data["hours_v1"]
            if not all(isinstance(t, dict) for t in (rows, catalogs, markers, parts)):
                return
            if catalogs.keys() != self.snap.rules.catalogs.keys():
                return
            if data["machine"] != self.snap.machine or data["base_stamp"] != stamp(
                self.snap.base
            ):
                return
            current = Current.parse(data["token"], data["current"])
            # Missing materialized files invalidate the shortcut. For writable files
            # a changed stamp will be handled in stage(), not mistaken for loss.
            for path, (old, _) in rows.items():
                dest = self.snap.destination(path)
                if self.snap.changes.fingerprint(dest) != old and self.snap.foreign(path):
                    return
            # Only expose a revision once every cache field has been checked.
            self.rows, self.catalogs, self.markers = rows, catalogs, markers
            self.parts = parts
            self.current = current
        except (
            KeyError,
            OSError,
            ValueError,
            TypeError,
        ):
            return

    def save(self, current, catalogs, parts):
        snap = self.snap
        if (
            self.current == current
            and self.catalogs == catalogs
            and self.markers == snap.markers
            and self.rows == snap.rows
            and self.parts == parts
        ):
            return
        raw = json.dumps(
            {
                "machine": snap.machine,
                "declarations": self.schema,
                "base_stamp": stamp(snap.base),
                "token": current.token,
                "current": current.payload(),
                "catalogs": catalogs,
                "markers": snap.markers,
                "rows": snap.rows,
                "hours_v1": parts,
            },
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode()
        snap.write(self.path, signature(self.key, raw) + raw)
