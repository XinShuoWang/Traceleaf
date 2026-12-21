"""Resolve message metadata from the indexed Feishu revision only."""

import html

from search.provenance import match_heading, set_time

from .messages import HEADING, TITLES


def chat(row, doc, text, newest):
    row["source"] = "飞书"
    if doc is None:
        return
    parts = row["file"].rsplit("/", 3)
    if len(parts) != 4 or parts[1] not in TITLES:
        return
    kind, day = parts[1], parts[3].removesuffix(".md")
    lines = doc.split("\n")
    prefix, suffix = f"# 飞书 · {TITLES[kind]} · ", " · " + day
    if not lines[0].startswith(prefix) or not lines[0].endswith(suffix):
        return
    name = lines[0][len(prefix) : -len(suffix)]
    row.update(source_name=html.unescape(name), chat_type=kind)
    set_time(row, day, "day")
    hit = match_heading(row, lines, HEADING, text, newest)
    if hit:
        row.update(sender=html.unescape(hit["sender"]), message_id=hit["id"])
        if hit["thread"] != "-":
            row["thread_id"] = hit["thread"]
        set_time(row, f"{day}T{hit['clock']}+08:00", "message")
