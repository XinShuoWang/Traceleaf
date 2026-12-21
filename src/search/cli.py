"""Command parsing and rendering, independent of the search provider."""

import argparse
import json

from .service import search

LABELS = {
    "message": "发送时间",
    "turn": "对话时间",
    "event": "原文时间",
    "modified": "文件修改时间",
    "archived": "归档时间",
    "session_date": "会话日期",
    "day": "聊天日期",
    "unknown": "时间未知",
}


def display(rows):
    if not rows:
        print("未找到匹配结果")
    for row in rows:
        info = [
            row["source"],
            row.get("source_name"),
            row.get("machine"),
            row.get("sender") or row.get("role"),
        ]
        basis = row["time_basis"]
        date = LABELS.get(basis, basis) + " " + (row["timestamp"] or "")
        print(" · ".join(str(v) for v in [date.strip(), *info] if v))
        print(f"{row['file']}:{row.get('line', 1)} {row['docid']}  {row['score']:.2f}")
        print(row.get("snippet", "").strip(), end="\n\n")


def query(backend, registry, machine, max_results, op, rest):
    parser = argparse.ArgumentParser(prog=f"traceleaf {op}", allow_abbrev=False)
    parser.add_argument("terms", nargs="+")
    parser.add_argument("--sort", choices=["relevance", "time"], default="relevance")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_intermixed_args(rest)
    text = " ".join(" ".join(args.terms).split())
    if not text or text.startswith("-"):
        parser.error("请输入有效的查询内容")
    limit = 8 if op == "lookup" else int(max_results)
    newest = args.sort == "time"
    rows = search(backend, registry, machine, op, text, newest, limit)
    if args.json or op == "lookup":
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        display(rows)
