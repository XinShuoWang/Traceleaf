"""Interpret the indexed daily-page format produced by this source."""

import re

from search.provenance import match_heading, set_time

MESSAGE = re.compile(r"## (\d\d:\d\d:\d\d) · (.*)$")


def chat(row, doc, text, newest):
    row["source"] = "企业微信"
    if doc is None:
        return
    lines = doc.split("\n")
    day = row["file"].rsplit("/", 1)[-1].removesuffix(".md")
    row["source_name"] = (
        lines[0].removeprefix("# 企业微信 · ").removesuffix(" · " + day)
    )
    set_time(row, day, "day")
    heading = match_heading(row, lines, MESSAGE, text, newest)
    if heading:
        row["sender"] = heading[2]
        set_time(row, f"{day}T{heading[1]}+08:00", "message")
