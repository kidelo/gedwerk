"""Models for diff findings: :class:`Diff` (list of changes) and the kind enum.

A single finding is a :class:`.DiffChange` carrying the record kind (``INDI``
or ``FAM``), the matching identity used to pair the two records, and the list
of field-level deltas (old -> new values).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ChangeKind(str, Enum):
    """What kind of change a single :class:`DiffChange` describes."""

    ADDED = "added"
    REMOVED = "removed"
    CHANGED = "changed"


@dataclass
class DiffChange:
    """One record-level change.

    :param kind: :class:`ChangeKind`.
    :param record: ``"INDI"`` or ``"FAM"``.
    :param identity: dict with the matching fields (e.g. name, birth, death).
    :param pointer_a: pointer in the *old* file (empty string when added).
    :param pointer_b: pointer in the *new* file (empty string when removed).
    :param fields: list of ``(field_name, old_value, new_value)`` triples
        (only set when ``kind == CHANGED``; otherwise empty).
    """

    kind: ChangeKind
    record: str
    identity: dict[str, Any] = field(default_factory=dict)
    pointer_a: str = ""
    pointer_b: str = ""
    fields: list[tuple[str, str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "kind": self.kind.value,
            "record": self.record,
            "identity": dict(self.identity),
            "pointer_a": self.pointer_a,
            "pointer_b": self.pointer_b,
        }
        if self.kind is ChangeKind.CHANGED and self.fields:
            d["fields"] = [{"name": n, "old": o, "new": n2} for (n, o, n2) in self.fields]
        return d


class Diff:
    """Aggregated result of :func:`diff_roots`; lists :class:`DiffChange`."""

    def __init__(self, changes: Sequence[DiffChange]) -> None:
        self._changes: list[DiffChange] = list(changes)

    def __iter__(self):  # type: ignore[no-untyped-def]
        return iter(self._changes)

    def __len__(self) -> int:
        return len(self._changes)

    @property
    def added(self) -> list[DiffChange]:
        return [c for c in self._changes if c.kind is ChangeKind.ADDED]

    @property
    def removed(self) -> list[DiffChange]:
        return [c for c in self._changes if c.kind is ChangeKind.REMOVED]

    @property
    def changed(self) -> list[DiffChange]:
        return [c for c in self._changes if c.kind is ChangeKind.CHANGED]

    @property
    def has_changes(self) -> bool:
        """True when any record was added, removed, or had a field change."""
        return bool(self.added) or bool(self.removed) or bool(self.changed)

    def to_dict(self) -> dict[str, Any]:
        return {
            "added": [c.to_dict() for c in self.added],
            "removed": [c.to_dict() for c in self.removed],
            "changed": [c.to_dict() for c in self.changed],
        }

    def to_json(self, **kwargs: Any) -> str:
        return json.dumps(self.to_dict(), **kwargs)
