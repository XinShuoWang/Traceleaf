"""Backend contract. A successful conditional swap makes all staged bytes readable."""

from dataclasses import dataclass
from typing import Iterable, Iterator, Protocol

Token = str  # opaque; use only for equality and conditional I/O


class StoreError(Exception):
    """Storage unavailable, access denied, or invalid data."""


class Conflict(StoreError):
    """A conditional write lost to a different writer."""


class Rejected(StoreError):
    """The server positively refused the write. There is no in-flight request."""


class OutcomeUnknown(StoreError):
    """The request may have reached the server. Check the receipt before replay."""


@dataclass(frozen=True)
class Value:
    data: bytes
    token: Token


class Missing:
    """Confirmed absence. As a precondition, create only if still absent."""


class Unchanged:
    """The caller's cached value is current."""


class WriteBatch(Protocol):
    def put_immutable(self, key: str, data: bytes) -> None: ...
    def replace_if(self, key: str, expected: Token | Missing, data: bytes) -> Token: ...


class ObjectStore(Protocol):
    def read(
        self, key: str, if_changed_since: Token | None = None
    ) -> Value | Missing | Unchanged: ...
    def read_many(self, keys: Iterable[str]) -> Iterator[tuple[str, bytes]]: ...
    def is_empty(self) -> bool: ...
    def batch(self) -> WriteBatch: ...


class Batch:
    """Shared single-use guard. Subclasses implement put and swap."""

    def __init__(self, store):
        self.store = store
        self.closed = False

    def _check(self):
        if self.closed:
            raise StoreError("写入批次已结束")

    def put_immutable(self, key, data):
        self._check()
        self.put(key, data)

    def replace_if(self, key, expected, data):
        self._check()
        self.closed = True
        return self.swap(key, expected, data)
