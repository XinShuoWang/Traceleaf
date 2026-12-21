"""A source may retain its archive and result format without an active collector."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar

from archive.records import RecordRules

W = TypeVar("W")
W_in = TypeVar("W_in", contravariant=True)
W_out = TypeVar("W_out", covariant=True)


class ArchiveWriter(Protocol):
    def write_page(self, relative_name: str, body: bytes) -> None: ...
    def load_checkpoint(self) -> dict: ...
    def save_checkpoint(self, value: dict) -> None: ...


class Source(Protocol[W_in]):
    def available(self) -> bool: ...
    def collect(self, writer: W_in) -> None: ...


class RecordPolicy(Protocol[W_out]):
    @property
    def folder(self) -> str: ...

    def register(self, rules: RecordRules) -> None: ...
    def writer(self, paths, changes, catalogs) -> W_out: ...


@dataclass(frozen=True)
class SourceSpec(Generic[W]):
    name: str
    collector: Source[W] | None
    records: RecordPolicy[W]
    provenance: Callable[[dict, str | None, str, bool], None]
