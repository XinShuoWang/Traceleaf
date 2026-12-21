"""Derive a stable Beijing hour from a machine page's original metadata."""

import io
import json
import re
from datetime import datetime, timedelta, timezone

from .origins import header
from .validation import MACHINE

BEIJING = timezone(timedelta(hours=8))
TURN = re.compile(rb"^## (?:User|Assistant) \[([^\]\r\n]+)\]\r?$", re.MULTILINE)
DATE = re.compile(rb"^date: (.+)$", re.MULTILINE)


def _format(local):
    return f"{local.year:04d}/{local.month:02d}/{local.day:02d}/{local.hour:02d}"


def hour_at(seconds: int) -> str:
    return _format(datetime.fromtimestamp(seconds, BEIJING))


def _hour(value, *, allow_date=False):
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            if not allow_date or dt.date().isoformat() != value:
                return None
            dt = dt.replace(tzinfo=BEIJING)
        return _format(dt.astimezone(BEIJING))
    except (ValueError, OverflowError):
        return None


def _document(body):
    origins = header(io.BytesIO(body)).get("origins", [])
    items = [item for item in origins if isinstance(item, dict)]
    if not items:
        return None
    # Match search provenance when identical bodies have several origins.
    item = next((o for o in items if o.get("event_at")), items[0])
    for key in ("event_at", "modified_at", "archived_at"):
        hour = _hour(item.get(key))
        if hour:
            return hour
    return None


def _session(body):
    # Appending turns must not move an existing session to a later hour.
    for match in TURN.finditer(body):
        hour = _hour(match[1].decode(errors="replace"))
        if hour:
            return hour
    if not body.startswith(b"---\n"):
        return None
    end = body.find(b"\n---\n", 4)
    field = DATE.search(body, 4, end) if end >= 0 else None
    if not field:
        return None
    try:
        return _hour(json.loads(field[1]), allow_date=True)
    except ValueError:
        return None


def event_hour(path: str, body: bytes) -> str | None:
    """Leave the fallback for untimed records to the caller."""
    machine, _, rest = path.partition("/")
    source, _, page = rest.partition("/")
    if not re.fullmatch(MACHINE, machine) or not page.endswith(".md"):
        return None
    try:
        if source == "documents":
            return _document(body)
        if source == "sessions":
            return _session(body)
    except RecursionError:
        # Malformed, deeply nested JSON cannot supply a trustworthy event time.
        pass
    return None
