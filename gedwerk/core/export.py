"""Flat export of a parsed GEDCOM tree to CSV and JSON (pure, no CLI I/O).

:func:`export_individual_rows` and :func:`export_family_rows` flatten every
top-level ``INDI`` and ``FAM`` record into plain dicts keyed by their GEDCOM
pointer, ready for CSV or JSON output.  The helpers never touch the tree and
never log names — they return data for the caller to write.
"""

from __future__ import annotations

import csv
import json
import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from gedcom.element.element import Element

_INDI_FIELDS = (
    "pointer",
    "name",
    "sex",
    "birth",
    "death",
    "given",
    "surname",
)

_FAM_FIELDS = (
    "pointer",
    "husb",
    "wife",
    "children",
    "married",
)


def _value(element: Element) -> str:
    return str(element.get_value() or "").strip()


def _child_value(element: Element, tag: str) -> str:
    for child in element.get_child_elements():
        if child.get_tag() == tag:
            return _value(child)
    return ""


def _given_surname(name: str) -> tuple[str, str]:
    """Split a ``NAME`` value into ``(given, surname)`` parts.

    Handles the slash form ``Given /Surname/`` and the comma form
    ``Surname, Given``; both may be empty.
    """
    name = name.strip()
    if not name:
        return "", ""
    m = re.search(r"/([^/]*)/", name)
    if m:
        return "", m.group(1).strip()
    if "," in name:
        surname, _, given = name.partition(",")
        return given.strip(), surname.strip()
    return name, ""


def _collect_refs(element: Element, tags: tuple[str, ...]) -> list[str]:
    out: list[str] = []
    for child in element.get_child_elements():
        if child.get_tag() in tags:
            ptr = _value(child)
            if ptr:
                out.append(ptr.split()[0])
    return out


def _event_date(element: Element, event: str) -> str:
    for child in element.get_child_elements():
        if child.get_tag() != event:
            continue
        for grandchild in child.get_child_elements():
            if grandchild.get_tag() == "DATE":
                return _value(grandchild)
    return ""


def export_individual_rows(root: Element) -> list[dict[str, Any]]:
    """Return one dict per ``INDI`` record (see ``_INDI_FIELDS``)."""
    rows: list[dict[str, Any]] = []
    for child in root.get_child_elements():
        if child.get_tag() != "INDI":
            continue
        name = _child_value(child, "NAME")
        given, surname = _given_surname(name)
        fams = _collect_refs(child, ("FAMS",))
        famc = _collect_refs(child, ("FAMC",))
        sex = _child_value(child, "SEX")
        rows.append(
            {
                "pointer": child.get_pointer() or "",
                "name": name,
                "sex": sex,
                "birth": _event_date(child, "BIRT"),
                "death": _event_date(child, "DEAT"),
                "given": given,
                "surname": surname,
                "fams": ",".join(fams),
                "famc": ",".join(famc),
            }
        )
    return rows


def export_family_rows(root: Element) -> list[dict[str, Any]]:
    """Return one dict per ``FAM`` record (see ``_FAM_FIELDS``)."""
    rows: list[dict[str, Any]] = []
    for child in root.get_child_elements():
        if child.get_tag() != "FAM":
            continue
        children = [_value(ref) for ref in child.get_child_elements() if ref.get_tag() == "CHIL"]
        rows.append(
            {
                "pointer": child.get_pointer() or "",
                "husb": _child_value(child, "HUSB"),
                "wife": _child_value(child, "WIFE"),
                "children": ",".join(children),
                "married": _event_date(child, "MARR"),
            }
        )
    return rows


def export_csv(indi: list[dict[str, Any]], fam: list[dict[str, Any]]) -> str:
    """Serialize *indi* + *fam* to CSV text (header row + one row each)."""
    import io as _io

    buffer = _io.StringIO()
    writer = csv.writer(buffer)
    if indi:
        writer.writerow(_INDI_FIELDS)
        for row in indi:
            writer.writerow([row.get(f, "") for f in _INDI_FIELDS])
    elif fam:
        writer.writerow(_FAM_FIELDS)
        for row in fam:
            writer.writerow([row.get(f, "") for f in _FAM_FIELDS])
    return buffer.getvalue()


def export_json(indi: list[dict[str, Any]], fam: list[dict[str, Any]]) -> str:
    """Serialize *indi* + *fam* to JSON text."""
    return json.dumps({"individuals": indi, "families": fam}, indent=2)


def write_csv(path: str, rows: list[list[str]]) -> None:
    """Write *rows* to *path* as CSV."""
    with open(path, "w", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerows(rows)
