"""Validate only physical paths. Logical archive paths remain encrypted."""

import re
from datetime import datetime

_HOUR = re.compile(rb"[0-9]{4}/[0-9]{2}/[0-9]{2}/[0-9]{2}")
_ID = re.compile(rb"[0-9a-f]{64}\.tl")


def check_hour(folder):
    if not _HOUR.fullmatch(folder):
        raise ValueError("时间目录格式异常")
    try:
        datetime(*map(int, folder.split(b"/")))
    except ValueError:
        raise ValueError("时间目录日期或小时无效") from None


def record_id(name: bytes) -> bytes:
    """Return the opaque filename from an hourly record."""
    if not isinstance(name, bytes):
        raise ValueError("密文记录路径必须是字节串")
    folder, sep, leaf = name.rpartition(b"/")
    if not sep or not _ID.fullmatch(leaf):
        raise ValueError("仅支持专用加密仓库或空仓库，不接受其他文件")
    check_hour(folder)
    return leaf
