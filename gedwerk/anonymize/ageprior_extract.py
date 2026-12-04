"""GEDCOM -> age-prior adapter.

Turns the parsed GEDCOM into the pure-math inputs of :mod:`gedwerk.core.ageprior`:

- a list of :class:`~gedwerk.core.ageprior.PedigreeRow` (one per
  parent-offspring triple, dam/sire split by the focal child's ``SEX``);
- a list of :class:`~gedwerk.core.ageprior.SiblingGroup` (one per FAM record's
  children, sharing both parents where both are recorded);
- a ``birth`` mapping (pointer -> birth year) for every individual whose BIRT
  (or, later in the pipeline, an estimated BIRT) is available.

Only the GEDCOM-facing glue lives here; the prior math itself stays in
``gedwerk.core.ageprior`` so it is testable without GEDCOM.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from ..core.ageprior import PedigreeRow, SiblingGroup
from .transforms.estimate import _year_of

if TYPE_CHECKING:
    from gedcom.element.element import Element


def extract(
    records: Mapping[str, Element],
) -> tuple[list[PedigreeRow], list[SiblingGroup], dict[str, int]]:
    """Build the pure-math inputs from a parsed GEDCOM *records* mapping.

    ``records`` is keyed by pointer (e.g. ``@I1@``) and the values are
    ``gedcom.element.element.Element`` objects (or anything compatible with
    ``get_tag`` / ``get_value`` / ``get_child_elements``); the adapter treats
    them as opaque and never mutates them.

    Returns ``(pedigree, sibling_groups, birth)``.  Individuals without a
    usable record, or with an unusable BIRT, are silently skipped.
    """
    pedigree: list[PedigreeRow] = []
    sibling_groups: list[SiblingGroup] = []
    birth: dict[str, int] = {}

    for pointer, el in records.items():
        tag = el.get_tag()
        if tag != "INDI" and tag != "FAM":
            continue
        if tag == "INDI":
            y = _year_of(el, "BIRT")
            if y is not None:
                birth[str(pointer)] = int(y)

    fams = [el for el in records.values() if el.get_tag() == "FAM"]
    for fam in fams:
        husband: str | None = None
        wife: str | None = None
        children: list[str] = []
        for child in fam.get_child_elements():
            tag = child.get_tag()
            if tag == "HUSB":
                husband = str(child.get_value())
            elif tag == "WIFE":
                wife = str(child.get_value())
            elif tag == "CHIL":
                children.append(str(child.get_value()))

        # Sibling group: this family's children are full-siblings of each
        # other (by construction they share the same two recorded parents if
        # both spouses are present; otherwise they share at least one parent
        # and are half-siblings — the core module treats them the same).
        # We need at least two children in the group to contribute a sibling
        # gap, and (optionally) both parents present.
        if len(children) >= 2:
            sibling_groups.append(
                SiblingGroup(
                    members=frozenset(children),
                    dam=wife,
                    sire=husband,
                )
            )

        for c in children:
            if c not in birth:
                continue
            if husband is not None and wife is not None and husband in birth and wife in birth:
                # The parent is "dam" for a male child's mother and "sire"
                # for a male child's father — but in GEDCOM the focal's sex
                # does not flip which parent is the mother: the mother is the
                # mother either way.  So dam = the WIFE pointer (parent on
                # the mother's side), sire = the HUSB pointer.
                if husband in birth:
                    pedigree.append(PedigreeRow(id=c, sire=husband))
                if wife in birth:
                    pedigree.append(PedigreeRow(id=c, dam=wife))
            elif husband is not None and husband in birth:
                pedigree.append(PedigreeRow(id=c, sire=husband))
            elif wife is not None and wife in birth:
                pedigree.append(PedigreeRow(id=c, dam=wife))

    return pedigree, sibling_groups, birth
