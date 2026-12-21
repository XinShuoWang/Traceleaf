"""Validate record envelopes before materialization. Source policies own their schemas."""

import json
import re
from pathlib import Path

MACHINE = r"[a-z0-9][a-z0-9_-]{0,47}"
CHECKPOINT = r"[a-z0-9-]+\.json"


def safe(dst):
    if dst.resolve() != dst:
        raise ValueError("拒绝链接路径")
    return dst


def visible(path):
    return all(
        part and not part.startswith(".") and "\\" not in part and part.isprintable()
        for part in path.split("/")
    )


def validate(path, data, rules, machine, *, incoming=False):
    """True if materializable. Unknown external cursors stay opaque in remote storage."""
    # Preserve existing machine archives whose UTF-8 names contain characters
    # such as emoji joiners. New relative names also pass the stricter writer.
    if any(not part or part.startswith(".") for part in path.split("/")) or "\n" in path:
        raise ValueError("归档路径异常")
    kind, _, rel = path.partition("/")
    if kind == "@state":
        if not re.fullmatch(rf"{MACHINE}/{CHECKPOINT}", rel):
            raise ValueError("状态路径异常")
        owner, name = rel.split("/")
        obj = json.loads(data)
        if name in rules.markers:
            rules.markers[name](obj)
            if not incoming and owner != machine:
                raise ValueError("禁止修改其他主机的状态")
            return True
        if not isinstance(obj, dict):
            raise ValueError("采集进度格式异常")
        if owner != machine:
            if not incoming:
                raise ValueError("禁止修改其他主机的状态")
            if name in rules.checkpoints:
                rules.checkpoints[name](obj)
            return False
        if name not in rules.checkpoints:
            raise ValueError(f"本机未知的采集状态 {name}，请启用对应的记录规则")
        rules.checkpoints[name](obj)
    elif kind.startswith("@"):
        if kind not in rules.shared:
            raise ValueError("未注册的共享归档")
        rules.shared[kind].validate(rel, data)
    elif not re.fullmatch(MACHINE, kind) or "/" not in rel or Path(rel).suffix != ".md":
        raise ValueError("归档路径异常")
    elif not incoming and kind != machine:
        raise ValueError("禁止修改其他主机的归档")
    return True
