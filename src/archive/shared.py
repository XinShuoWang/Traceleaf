"""Shared-source merge state is scoped to one attempt, never a push retry."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

from .changes import ChangeSet


@dataclass
class MergeContext:
    paths: object
    machine: str
    tmp: Path
    changes: ChangeSet
    catalogs: dict
    previous: dict
    markers: dict
    rows: dict


@dataclass
class Plan:
    """For moves, stage the new records before retiring any originals."""

    pending: dict[str, tuple[Path, Path]] = field(default_factory=dict)
    retire: set[str] = field(default_factory=set)
    extra: dict[str, bytes] = field(default_factory=dict)
    cleanup: Callable | None = None

    def finish(self, write):
        for target, staged in self.pending.values():
            write(target, staged.read_bytes())
        if self.cleanup:
            self.cleanup()


class HourlyPages(Protocol):
    """Optional wire format. A local shared page can span many encrypted records."""

    def split_hours(self, rel: str, body: bytes) -> dict[str, bytes]: ...
    def join_hours(self, rel: str, parts: dict[str, bytes]) -> bytes: ...


class SharedPolicy(Protocol):
    def validate(self, rel: str, data: bytes) -> None: ...
    def destination(self, paths, rel: str) -> Path: ...
    def merge(self, current: MergeContext, rel: str, incoming: Path) -> None: ...
    def plan(self, current: MergeContext) -> Plan: ...
    def records(self, current: MergeContext, plan: Plan): ...
