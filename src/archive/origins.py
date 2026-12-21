"""Source facts travel with imported Markdown. Do not use checkout or index times."""

import hashlib
import json
from datetime import UTC, datetime

PREFIX = b"---\ntraceleaf: "
END = b"\n---\n"


def explicit_time(raw):
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        raise ValueError("--time 请附带时区，例如 2026-12-17T14:30:00+08:00")
    return dt.isoformat()


def origin(rel, modified, label, when):
    result = {
        "kind": "file" if modified is not None else "note",
        "name": rel.as_posix(),
        "archived_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    if modified is not None:
        result["modified_at"] = datetime.fromtimestamp(modified / 1e9, UTC).isoformat(
            timespec="seconds"
        )
    if label:
        result["source"] = label
    if when:
        result["event_at"] = when
    return result


def wrap(body, origins):
    header = {"sha256": hashlib.sha256(body).hexdigest(), "origins": origins}
    return (
        PREFIX
        + json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode()
        + END
        + body
    )


def header(stream):
    if stream.read(len(PREFIX)) != PREFIX:
        return {}
    try:
        meta = json.loads(stream.readline())
    except ValueError:
        return {}
    if (
        stream.readline() != b"---\n"
        or not isinstance(meta, dict)
        or not isinstance(meta.get("sha256"), str)
        or not isinstance(meta.get("origins"), list)
    ):
        return {}
    return meta


def identity(item):
    return tuple(item.get(k) for k in ("kind", "name", "source", "event_at"))
