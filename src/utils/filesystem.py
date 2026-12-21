"""Atomic writes, stable traversal and file metadata."""

import hashlib
import json
import os
import stat
import tempfile
from pathlib import Path


def digest(p, alg="sha256"):
    with p.open("rb") as f:
        return hashlib.file_digest(f, alg).hexdigest()


def write(dst, b):
    if dst.is_symlink():
        raise ValueError("拒绝写入符号链接 " + str(dst))
    if dst.exists() and dst.read_bytes() == b:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=dst.parent, delete=False) as f:
            tmp = Path(f.name)
            f.write(b)
        tmp.replace(dst)
    except BaseException:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        raise
    return True


def files(folder):
    # Match the old files-first order without two Path.stat calls per entry.
    try:
        with os.scandir(folder) as entries:
            items = sorted(
                (x for x in entries if not x.name.startswith(".")), key=lambda x: x.name
            )
    except FileNotFoundError:
        return
    directories = []
    for entry in items:
        if entry.is_file(follow_symlinks=False):
            yield Path(entry.path)
        elif entry.is_dir(follow_symlinks=False):
            directories.append(Path(entry.path))
    for directory in directories:
        yield from files(directory)


def stamp(p):
    s = p.lstat()
    if not stat.S_ISREG(s.st_mode):
        raise ValueError("文件类型已改变，停止同步")
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]


def read_checked(p):
    before = stamp(p)
    data = p.read_bytes()
    if stamp(p) != before:
        raise ValueError("归档正在写入，请重试")
    return data, before


def load_json(path, fallback=None):
    try:
        return json.loads(path.read_bytes())
    except (OSError, ValueError):
        return fallback


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()
