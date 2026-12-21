"""Built-in document and session resolvers plus line-based matching helpers."""

import io
import json
import re
from dataclasses import dataclass
from datetime import datetime

from archive.origins import PREFIX, header

TURN = re.compile(r"## (User|Assistant)(?: \[([^\]]+)\])?$")


def set_time(row, value, kind):
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value)
        except ValueError:
            return
        if dt.tzinfo is not None or (
            kind in ("session_date", "day") and len(value) == 10
        ):
            row.update(timestamp=value, time_basis=kind)


def generic(row, doc, text, newest):
    """Recognize portable document headers even without a local collector."""
    if doc and doc.startswith(PREFIX.decode()):
        document(row, doc, text, newest)


def document(row, doc, text, newest):
    if doc is None:
        return
    name = row["file"].rsplit("/", 1)[-1]
    meta = header(io.BytesIO(doc.encode()))
    origins = [o for o in meta.get("origins", []) if isinstance(o, dict)]
    row.update(source="文档", source_name=name, origins=origins)
    if not origins:
        return
    # A later import does not turn an old statement into a new one.
    item = next((o for o in origins if o.get("event_at")), origins[0])
    row.update(
        source="笔记" if item.get("kind") == "note" else "文档",
        source_name=item.get("source") or item.get("name") or name,
        archived_at=item.get("archived_at"),
    )
    for key, kind in (
        ("event_at", "event"),
        ("modified_at", "modified"),
        ("archived_at", "archived"),
    ):
        if item.get(key):
            set_time(row, item[key], kind)
            break
    if row.get("line", 0) <= 3:
        row["snippet"] = doc.split("\n", 3)[-1][:300]


@dataclass(frozen=True)
class Match:
    line: int
    heading: re.Match
    snippet: str | None


def locate(lines, rule, line, text, newest):
    """Retain separate literal and ranked hits, each tied to one heading."""
    current = ranked = literal = None
    needle = text.casefold()
    for n, content in enumerate(lines, 1):
        heading = rule.fullmatch(content)
        if heading:
            current = heading
        if not current:
            continue
        if n == line:
            ranked = Match(n, current, None)
            if not newest:
                return ranked
        # In relevance mode, a title may repeat a later user's actual words.
        if (newest or n > line) and needle in content.casefold():
            literal = (n, current)
            if not newest:
                break
    if literal is None:
        return ranked
    n, heading = literal
    snippet = [lines[n - 1]]
    for extra in lines[n : n + 2]:
        if rule.fullmatch(extra):
            break
        snippet.append(extra)
    return Match(n, heading, "\n".join(snippet).rstrip()[:300])


def match_heading(row, lines, rule, text, newest):
    match = locate(lines, rule, row.get("line", 1), text, newest)
    if not match:
        return None
    if match.snippet is not None:
        row.update(line=match.line, snippet=match.snippet)
    return match.heading


def session(row, doc, text, newest):
    # A tool may group sessions into nested directories below its name.
    path = "/" + row["file"]
    source = path.rpartition("/sessions/")[2].partition("/")[0]
    row.update(source=source, source_name=row.get("title"))
    if doc is None:
        return
    front = doc.partition("\n---\n")[0]
    for field in ("date", "session_id"):
        found = re.search(rf"^{field}: (.+)$", front, re.MULTILINE)
        if found:
            try:
                value = json.loads(found[1])
            except ValueError:
                continue
            if field == "date":
                set_time(row, value, "session_date")
            else:
                row["session_id"] = value
    heading = match_heading(row, doc.split("\n"), TURN, text, newest)
    if heading:
        row["role"] = heading[1].lower()
        set_time(row, heading[2], "turn")
