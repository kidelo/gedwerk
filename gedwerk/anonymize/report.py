"""Per-person audit report (on by default, opt out with ``--no-report``).

When a report path is set (the CLI defaults to ``<output>.csv``; ``--no-report``
passes ``None``) one CSV row is written per input individual, capturing the
person's name, their *original* birth/death dates as recorded in the source,
the birth-year estimate (if enabled), and whether the pipeline decided to
privatise them.

Because the report deliberately contains personal data (including data about
living people), it is an *operator* artifact written next to the output file,
and it is deliberately **not** part of the ``logging`` stream, which continues
to emit counts and confidence levels only - never names, dates or pointer
values.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from gedcom.element.element import Element


@dataclass
class Person:
    """One person's audit row (all values stored as plain strings)."""

    pointer: str
    name: str = ""
    sex: str = ""
    birth: str = ""
    death: str = ""
    est_birth: str = ""
    est_confidence: str = ""
    est_note: str = ""
    est_anchor_kinds: str = ""
    private: str = ""
    final_name: str = ""


_HEADER = (
    "pointer",
    "name",
    "sex",
    "birth",
    "death",
    "estimated_birth",
    "est_confidence",
    "est_note",
    "est_anchor_kinds",
    "private",
    "final_name",
)


class AuditReporter:
    """Collect one :class:`Person` row per individual and write a CSV."""

    def __init__(self) -> None:
        self._people: dict[int, Person] = {}
        self._by_pointer: dict[str, Person] = {}

    def _find(self, element: Element) -> Person:
        """Return the row for *element*, creating one if needed.

        Identity keying keeps the rows distinct even if a later renumbering
        step reassigns the same pointer string to a different element.
        """
        person = self._people.get(id(element))
        if person is None:
            pointer: str = element.get_pointer() or ""
            person = Person(pointer=pointer)
            self._people[id(element)] = person
            self._by_pointer[pointer] = person
        return person

    def __len__(self) -> int:
        return len(self._people)

    def snapshot(self, element: Element) -> None:
        """Capture the person's name, sex, and *original* birth/death dates.

        Call this *before* any transformer runs, so the pristine source values
        are recorded even if a later step strips or rewrites them.
        """
        if not (element.get_pointer() or ""):
            return
        person = self._find(element)
        person.name = _name(element)
        person.sex = _sex(element)
        person.birth = _raw_date(element, "BIRT")
        person.death = _raw_date(element, "DEAT")

    def note_estimate(
        self,
        pointer: str,
        decade: int | None,
        confidence: str,
        note: str,
        anchor_kinds: tuple[str, ...] = (),
    ) -> None:
        """Record the birth-year estimate (or why it was skipped) for *pointer*."""
        person = self._by_pointer.get(pointer)
        if person is None:
            return
        if decade is not None:
            person.est_birth = str(decade)
            person.est_confidence = confidence
        person.est_note = note
        person.est_anchor_kinds = ",".join(anchor_kinds)

    def finalize(self, element: Element, is_private: bool) -> None:
        """Record the final decision (private or not) and resulting name.

        Also re-keys the row's ``pointer`` so callers see the *final* id (the
        snapshot captured at pipeline start may predate any downstream
        renumbering step).
        """
        pointer = element.get_pointer()
        if not pointer:
            return
        person = self._find(element)
        person.pointer = pointer
        person.private = "yes" if is_private else "no"
        person.final_name = _name(element)

    def write(self, path: Path) -> None:
        """Write the collected rows to *path* as CSV (UTF-8)."""
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(_HEADER)
            for person in self._people.values():
                writer.writerow(
                    [
                        person.pointer,
                        person.name,
                        person.sex,
                        person.birth,
                        person.death,
                        person.est_birth,
                        person.est_confidence,
                        person.est_note,
                        person.est_anchor_kinds,
                        person.private,
                        person.final_name,
                    ]
                )


def _name(element: Element) -> str:
    for child in element.get_child_elements():
        if child.get_tag() == "NAME":
            value: str = child.get_value()
            if value.strip():
                return value.strip()
    return ""


def _sex(element: Element) -> str:
    for child in element.get_child_elements():
        if child.get_tag() == "SEX":
            value: str = child.get_value()
            return value.strip().upper()
    return ""


def _raw_date(element: Element, event: str) -> str:
    """Return the raw ``DATE`` string under *event* (e.g. ``12 JAN 1927``)."""
    for child in element.get_child_elements():
        if child.get_tag() != event:
            continue
        for grandchild in child.get_child_elements():
            if grandchild.get_tag() == "DATE":
                value: str = grandchild.get_value()
                return value.strip()
    return ""
