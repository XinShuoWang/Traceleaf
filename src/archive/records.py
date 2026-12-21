"""Record declarations are independent of installed collectors and credentials."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from archive.shared import HourlyPages, SharedPolicy
from archive.validation import CHECKPOINT, safe, visible
from utils.filesystem import encode


def json_object(value):
    if not isinstance(value, dict):
        raise ValueError("采集进度必须是 JSON 对象")


class RecordRules:
    """One write allowlist, shared namespaces, and explicit editable catalogs."""

    def __init__(self):
        self.checkpoints = {}
        self.markers = {}
        self.shared: dict[str, SharedPolicy] = {}
        self.hourly: dict[str, HourlyPages] = {}
        self.catalogs = {}

    def checkpoint(self, name, validator=json_object, *, marker=False):
        if not re.fullmatch(CHECKPOINT, name):
            raise ValueError("非法的进度文件名")
        if name in self.checkpoints or name in self.markers:
            raise ValueError(f"重复的进度声明 {name}")
        target = self.markers if marker else self.checkpoints
        target[name] = validator

    def namespace(self, name, policy, *, catalog=False, hourly=False):
        if not re.fullmatch("@[a-z0-9-]+", name) or name == "@state":
            raise ValueError("非法的共享目录名")
        if name in self.shared or name in self.catalogs:
            raise ValueError(f"重复的共享目录 {name}")
        if hourly:
            if catalog or not all(
                callable(getattr(policy, op, None)) for op in ("split_hours", "join_hours")
            ):
                raise ValueError("按小时存储的共享页面必须提供拆分和还原方法")
            self.hourly[name] = policy
        target = self.catalogs if catalog else self.shared
        target[name] = policy


@dataclass(frozen=True)
class MachinePages:
    folder: str
    checkpoint: str | None = None
    validator: Callable = json_object

    def __post_init__(self):
        if not visible(self.folder) or self.folder.startswith("@"):
            raise ValueError("无效的本机归档目录")

    def register(self, rules):
        if self.checkpoint is not None:
            rules.checkpoint(self.checkpoint, self.validator)

    def writer(self, paths, changes, catalogs):
        state = paths.state / self.checkpoint if self.checkpoint else None
        return PageWriter(paths.local / self.folder, state, self.validator, changes.write)


class PageWriter:
    """The collector receives no Context, root selection or raw ChangeSet."""

    def __init__(self, root, state, validate, write):
        self._root = safe(root)
        self._state = safe(state) if state else None
        self._validate = validate
        self._write = write

    def write_page(self, relative_name, body):
        name = str(relative_name)
        if not visible(name) or Path(name).suffix != ".md":
            raise ValueError("归档仅接受可见的相对 Markdown 路径")
        self._write(safe(self._root / name), body)

    def load_checkpoint(self):
        if self._state is None:
            raise ValueError("该来源未声明进度文件")
        if not self._state.exists():
            return {}
        value = json.loads(safe(self._state).read_bytes())
        json_object(value)
        self._validate(value)
        return value

    def save_checkpoint(self, value):
        if self._state is None:
            raise ValueError("该来源未声明进度文件")
        json_object(value)
        self._validate(value)
        self._write(safe(self._state), encode(value))
