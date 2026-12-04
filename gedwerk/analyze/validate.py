"""Structural and chronology validation over a parsed GEDCOM tree (read-only).

Two families of findings:

* **structural (``E_*`` errors, drive exit code 1)** — missing ``HEAD``,
  duplicate ``HEAD``, missing ``TRLR`` (warning), duplicate top-level
  pointers, dangling cross-references, and death-before-birth;
* **chronology (``W_*`` warnings)** — child before parent, parent age outside
  the plausible window (< 12 / > 80), lifespan over 110 years, marriage before
  a spouse's birth, and one-way links between an individual and a family.

Findings carry a record pointer and a short, name-free message.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from ..core.dates import extract_year
from .graph import Graph, build_graph  # noqa: E402
from .model import Report

if TYPE_CHECKING:
    from gedcom.element.element import Element

LOG = logging.getLogger(__name__)

# Cross-reference tags that may point at another record.
_REF_TAGS = frozenset({"FAMS", "FAMC", "HUSB", "WIFE", "CHIL", "SOUR", "OBJE"})
_VALID_SEX = frozenset({"M", "F", "U", "X"})

_MIN_PARENT_AGE = 12
_MAX_PARENT_AGE = 80
_MAX_LIFESPAN = 110


def _event_year(element: Element, event: str) -> int | None:
    """Return the year of the first ``DATE`` under *event* (or ``None``)."""
    for child in element.get_child_elements():
        if child.get_tag() != event:
            continue
        for grandchild in child.get_child_elements():
            if grandchild.get_tag() == "DATE":
                value: str = grandchild.get_value()
                return extract_year(value)
    return None


def _pointer(element: Element) -> str:
    return element.get_pointer() or ""


# ---------------------------------------------------------------------------
# structural checks
# ---------------------------------------------------------------------------


def _check_head(root: Element, report: Report) -> None:
    heads = 0
    for c in root.get_child_elements():
        if c.get_tag() == "HEAD":
            heads += 1
    if heads == 0:
        report.add("E_MISS_HEAD", "error", "", "no top-level HEAD record present")
    elif heads > 1:
        report.add(
            "E_DUP_HEAD", "error", "", f"{heads} top-level HEAD records (exactly one is valid)"
        )


def _check_dup_pointers(root: Element, report: Report) -> None:
    seen: dict[str, int] = {}
    for c in root.get_child_elements():
        p: str = _pointer(c)
        if not p:
            continue
        seen[p] = seen.get(p, 0) + 1
    for p, n in seen.items():
        if n > 1:
            report.add("E_DUP_PTR", "error", p, f"pointer repeats on {n} top-level records")


def _ref_pointer(ref: Element) -> str:
    """Return the pointer referenced by a CHIL/HUSB/WIFE/FAMS/FAMC/SOUR/OBJE line.

    In GEDCOM, cross-references are stored as the *value* of the line
    (``1 CHIL @I3@`` -> value ``"@I3@"``), not on the child's pointer, so we
    read the value rather than :meth:`Element.get_pointer`.
    """
    value: str = ref.get_value() or ""
    return value.split()[0] if value else ""


def _check_dangling(root: Element, pointers: set[str], report: Report) -> None:
    for c in root.get_child_elements():
        if c.get_tag() not in ("INDI", "FAM"):
            continue
        for ref in c.get_child_elements():
            tag: str = ref.get_tag()
            ptr: str = _ref_pointer(ref)
            if tag in _REF_TAGS and ptr and ptr not in pointers:
                report.add("E_DANG_REF", "error", _pointer(c), f"{tag} references unknown pointer")


def _check_death_before_birth(indi: Element, report: Report) -> None:
    b: int | None = _event_year(indi, "BIRT")
    d: int | None = _event_year(indi, "DEAT")
    if b is not None and d is not None and d < b:
        report.add("E_DEAT_BEFORE_BIRT", "error", _pointer(indi), "death year precedes birth year")


def _check_trailer(root: Element, report: Report) -> None:
    for c in root.get_child_elements():
        if c.get_tag() == "TRLR":
            return
    report.add("W_MISSING_TRLR", "warning", "", "no top-level TRLR record (required by GEDCOM 5.5)")


def _name_value(indi: Element) -> str:
    for c in indi.get_child_elements():
        if c.get_tag() == "NAME":
            return str(c.get_value() or "")
    return ""


def _check_duplicate_indi(indi: dict[str, Element], report: Report) -> None:
    seen: dict[tuple[str, int | None], list[str]] = {}
    for p, elem in indi.items():
        if _event_year(elem, "DEAT") is not None:
            continue
        key = (" ".join(_name_value(elem).lower().split()), _event_year(elem, "BIRT"))
        seen.setdefault(key, []).append(p)
    for pointers in seen.values():
        if len(pointers) < 2:
            continue
        report.add(
            "W_DUP_INDI",
            "warning",
            pointers[0],
            f"{len(pointers)} living individuals share the same name and birth year",
        )


# ---------------------------------------------------------------------------
# chronology checks
# ---------------------------------------------------------------------------


def _check_asym_link(graph: Graph, report: Report) -> None:
    for p, families in graph.indi_fams.items():
        for f in families:
            if f in graph.fam_spouses and p not in graph.fam_spouses[f]:
                report.add("W_ASYM_LINK", "warning", p, "FAMS link has no matching HUSB/WIFE")
    for p, families in graph.indi_famc.items():
        for f in families:
            if f in graph.fam_children and p not in graph.fam_children[f]:
                report.add("W_ASYM_LINK", "warning", p, "FAMC link has no matching CHIL")
    for f, spouses in graph.fam_spouses.items():
        for p in spouses:
            if p not in graph.indi_fams or f not in graph.indi_fams[p]:
                report.add("W_ASYM_LINK", "warning", p, "HUSB/WIFE reference has no FAMS link")
    for f, children in graph.fam_children.items():
        for p in children:
            if p not in graph.indi_famc or f not in graph.indi_famc[p]:
                report.add("W_ASYM_LINK", "warning", p, "CHIL reference has no FAMC link")


def _check_age_windows(indi: Element, report: Report) -> None:
    b: int | None = _event_year(indi, "BIRT")
    d: int | None = _event_year(indi, "DEAT")
    if b is not None and d is not None and d - b > _MAX_LIFESPAN:
        report.add(
            "W_LIFESPAN_GT_110",
            "warning",
            _pointer(indi),
            f"lifespan exceeds {_MAX_LIFESPAN} years",
        )


def _check_child_windows(graph: Graph, indi_year: dict[str, int | None], report: Report) -> None:
    for f, children in graph.fam_children.items():
        for c in children:
            cy: int | None = indi_year.get(c)
            if cy is None:
                continue
            for p in graph.fam_spouses.get(f, set()):
                py: int | None = indi_year.get(p)
                if py is None:
                    continue
                if cy < py:
                    report.add("W_CHILD_BEFORE_PARENT", "warning", c, "child born before a parent")
                    continue
                age: int = cy - py
                if age < _MIN_PARENT_AGE:
                    report.add(
                        "W_PARENT_TOO_YOUNG",
                        "warning",
                        p,
                        f"parent at most {age} at child's birth",
                    )
                elif age > _MAX_PARENT_AGE:
                    report.add(
                        "W_PARENT_TOO_OLD",
                        "warning",
                        p,
                        f"parent at least {age} at child's birth",
                    )


def _check_marr_before_spouse_birth(
    fam: Element, indi_year: dict[str, int | None], report: Report
) -> None:
    my: int | None = _event_year(fam, "MARR")
    if my is None:
        return
    for ref in fam.get_child_elements():
        tag: str = ref.get_tag()
        if tag not in ("HUSB", "WIFE"):
            continue
        p: str = _ref_pointer(ref)
        py: int | None = indi_year.get(p)
        if py is not None and my < py:
            report.add(
                "W_MARR_BEFORE_SPOUSE_BIRTH",
                "warning",
                p,
                "marriage date precedes spouse birth year",
            )


def _check_sex(indi: Element, report: Report) -> None:
    for c in indi.get_child_elements():
        if c.get_tag() != "SEX":
            continue
        value: str = str(c.get_value() or "").strip().upper()
        if value and value not in _VALID_SEX:
            report.add(
                "W_BAD_SEX", "warning", _pointer(indi), f"SEX value {value!r} not in M/F/U/X"
            )
        return


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------


def validate(root: Element) -> Report:
    """Run every check over *root* and return the aggregated :class:`Report`."""
    report: Report = Report()

    _check_head(root, report)
    _check_dup_pointers(root, report)
    _check_trailer(root, report)

    graph: Graph = build_graph(root)
    _check_dangling(root, graph.pointers, report)

    indi: dict[str, Element] = {}
    fams: dict[str, Element] = {}
    for c in root.get_child_elements():
        tag: str = c.get_tag()
        p: str = c.get_pointer() or ""
        if tag == "INDI" and p:
            indi[p] = c
            _check_death_before_birth(c, report)
            _check_age_windows(c, report)
            _check_sex(c, report)
        elif tag == "FAM" and p:
            fams[p] = c

    indi_year: dict[str, int | None] = {p: _event_year(elem, "BIRT") for p, elem in indi.items()}
    _check_asym_link(graph, report)
    _check_child_windows(graph, indi_year, report)
    _check_duplicate_indi(indi, report)
    for fam in fams.values():
        _check_marr_before_spouse_birth(fam, indi_year, report)

    LOG.debug(
        "validated %d INDI / %d FAM -> %d errors, %d warnings",
        len(indi),
        len(fams),
        len(report.errors),
        len(report.warnings),
    )
    return report
