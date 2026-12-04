"""Statistics over a parsed GEDCOM tree (read-only).

Counters and ranges for top-level ``INDI`` and ``FAM`` records:
sex breakdown, birth/death year ranges, name-missing count,
orphan individuals (no ``FAMS`` / ``FAMC``), and a birth-date precision
breakdown (full / approximate / partial / missing) via
:func:`gedwerk.core.dates.classify_birth_date`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..core.dates import classify_birth_date, extract_year

if TYPE_CHECKING:
    from gedcom.element.element import Element


def _bump(d: dict[str, int | None], key: str) -> None:
    """Increment ``d[key]`` (stored as ``int`` even though the type allows ``None``)."""
    cur = d.get(key)
    d[key] = (cur + 1) if isinstance(cur, int) else 1


@dataclass
class Stats:
    """Aggregate counters for a single GEDCOM file."""

    individuals: int = 0
    families: int = 0
    sex: dict[str, int] = field(default_factory=dict)
    birth_year: dict[str, int | None] = field(default_factory=dict)
    death_year: dict[str, int | None] = field(default_factory=dict)
    name_missing: int = 0
    orphans: int = 0
    birth_date_precision: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.sex:
            self.sex = {"M": 0, "F": 0, "U": 0, "X": 0, "other": 0}
        if not self.birth_year:
            self.birth_year = {"min": None, "max": None, "missing": 0}
        if not self.death_year:
            self.death_year = {"min": None, "max": None, "missing": 0}
        if not self.birth_date_precision:
            self.birth_date_precision = {
                "full": 0,
                "approximate": 0,
                "partial": 0,
                "missing": 0,
            }

    def to_dict(self) -> dict[str, Any]:
        return {
            "individuals": self.individuals,
            "families": self.families,
            "sex": dict(self.sex),
            "birth_year": dict(self.birth_year),
            "death_year": dict(self.death_year),
            "name_missing": self.name_missing,
            "orphans": self.orphans,
            "birth_date_precision": dict(self.birth_date_precision),
        }


def _event_date(indi: Element, event: str) -> str:
    """Return the raw ``DATE`` string under *event*, or ``""``."""
    for child in indi.get_child_elements():
        if child.get_tag() != event:
            continue
        for grandchild in child.get_child_elements():
            if grandchild.get_tag() == "DATE":
                value: str = grandchild.get_value()
                return value
    return ""


def _name_present(indi: Element) -> bool:
    for child in indi.get_child_elements():
        if child.get_tag() != "NAME":
            continue
        value: str = str(child.get_value() or "")
        tokens = [t.strip() for t in value.split("/") if t.strip()]
        if tokens:
            return True
    return False


def _has_family_link(indi: Element) -> bool:
    return any(c.get_tag() in ("FAMS", "FAMC") for c in indi.get_child_elements())


def collect_stats(root: Element) -> Stats:
    """Walk *root* and tally :class:`Stats`."""
    s: Stats = Stats()
    birth_years: list[int] = []
    death_years: list[int] = []
    precision: dict[str, int] = {"full": 0, "approximate": 0, "partial": 0, "missing": 0}

    for child in root.get_child_elements():
        tag: str = child.get_tag()
        if tag == "FAM":
            s.families += 1
            continue
        if tag != "INDI":
            continue
        s.individuals += 1

        sex = ""
        for c in child.get_child_elements():
            if c.get_tag() == "SEX":
                sex = str(c.get_value() or "").strip().upper()
                break
        if sex:
            if sex in ("M", "F", "U", "X"):
                s.sex[sex] = s.sex.get(sex, 0) + 1
            else:
                s.sex["other"] += 1

        bir = _event_date(child, "BIRT")
        if bir:
            y = extract_year(bir)
            if y is not None:
                birth_years.append(y)
            precision[classify_birth_date(bir)] += 1
        else:
            precision["missing"] += 1
            _bump(s.birth_year, "missing")

        dea = _event_date(child, "DEAT")
        if dea:
            y2 = extract_year(dea)
            if y2 is not None:
                death_years.append(y2)
        else:
            _bump(s.death_year, "missing")

        if not _name_present(child):
            s.name_missing += 1

        if not _has_family_link(child):
            s.orphans += 1

    if birth_years:
        s.birth_year["min"] = min(birth_years)
        s.birth_year["max"] = max(birth_years)
    if death_years:
        s.death_year["min"] = min(death_years)
        s.death_year["max"] = max(death_years)
    s.birth_date_precision = precision
    return s
