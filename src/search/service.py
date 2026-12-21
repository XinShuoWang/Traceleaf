"""Resolve source metadata before ranking and truncating search results."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol


@dataclass(frozen=True)
class Candidate:
    row: dict
    collection: str
    path: str
    doc: str | None  # Only text from the indexed revision represented by this hit.


class SearchBackend(Protocol):
    def candidates(
        self, op: str, text: str, limit: int | None
    ) -> Iterable[Candidate]: ...


def time_key(row):
    if not row["timestamp"]:
        return float("-inf")
    value = datetime.fromisoformat(row["timestamp"])
    if value.tzinfo is None:
        # Day precision uses midnight UTC for ranking only.
        value = value.replace(tzinfo=UTC)
    return value.timestamp()


def search(backend: SearchBackend, registry, machine, op, text, newest, limit):
    rows = []
    for hit in backend.candidates(op, text, None if newest else limit):
        parts = tuple(hit.path.split("/"))
        owner = machine
        if hit.collection == "shared":
            if parts[0].startswith("@"):
                owner = None
            else:
                owner, parts = parts[0], parts[1:]
        row = dict(
            hit.row, timestamp=None, time_basis="unknown", source="归档", machine=owner
        )
        if parts:
            resolve = registry.resolver(parts)
            resolve(row, hit.doc, text, newest)
        rows.append(row)
    if newest:
        rows.sort(key=time_key, reverse=True)
    return rows[:limit]
