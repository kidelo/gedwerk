"""Restrict the annotated tree to the records that actually carry a marker.

Used in the ``--annotate --changes-only`` (delta) run.  After
:class:`EstimateBirthTransformer` and :class:`DeathMarkerTransformer` have run,
this transformer keeps exactly:

* the top-level ``HEAD`` record (unchanged, including the provenance NOTE);
* the top-level ``INDI`` records that currently carry an EST-band birth date
  (``BIRT / DATE`` value starting with ``EST BT`` or ``EST ``) *or* a bare
  ``DEAT`` line (a ``DEAT`` child with no ``DATE`` grandchild);
* the top-level ``FAM`` records where at least one of ``HUSB``/``WIFE``/``CHIL``
  is in that kept INDI set;
* the trailing ``TRLR`` (always kept, required by the GEDCOM 5.5 format).

Everything else is **dropped**: unchanged INDI, orphan FAM, every top-level
``OBJE``/``SOUR``/``NOTE``/``SUBM`` record, and the corresponding
``1 OBJE @..@`` / ``1 SOUR @..@`` sub-lines on the kept INDI / FAM.  Because a
kept FAM may reference a *dropped* member (and a kept INDI a dropped FAM), the
member / family-link sub-lines (``FAMS`` / ``FAMC`` / ``HUSB`` / ``WIFE`` /
``CHIL``) that point at a pointer outside the kept set are stripped as well,
so no dangling reference survives.

The kept records retain their original pointers (no renumbering).  Because the
keep decision is made on the *current* state of the tree (not on a per-run
write counter), a second run over an already-delta'd file is byte-identical
(idempotent).
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .base import PipelineContext, Transformer

if TYPE_CHECKING:
    from gedcom.element.element import Element

LOG = logging.getLogger(__name__)

# Sub-line tags that point to top-level records we always drop (OBJE / SOUR),
# plus the family-link tags that may point at a DROPPED INDI / FAM member.
# Removed from kept INDI / FAM so no dangling references survive in the delta.
_DROP_SUB_TAGS = {"FAMC", "FAMS", "HUSB", "WIFE", "CHIL", "OBJE", "SOUR"}
# Top-level record types that are allowed to survive (in addition to INDI / FAM).
_KEEP_TOP_TAGS = {"HEAD", "TRLR"}


class ChangesOnlyTransformer(Transformer):
    """Keep only INDI with an EST band or bare DEAT + their FAMs; drop the rest."""

    def transform(self, root: Element, ctx: PipelineContext) -> None:
        kept_indi = self._collect_changed_indi(root)
        kept_fam = self._families_with_kept_member(root, kept_indi)
        kept_pointers: set[str] = kept_indi | kept_fam
        removed_indi = 0
        removed_other = 0
        for child in list(root.get_child_elements()):
            tag: str = child.get_tag()
            pointer: str = child.get_pointer()
            if tag == "INDI":
                if pointer and pointer in kept_indi:
                    self._strip_dangling_sub_refs(child, kept_pointers)
                    continue
                root.get_child_elements().remove(child)
                removed_indi += 1
                continue
            if tag == "FAM":
                if pointer and pointer in kept_fam:
                    self._strip_dangling_sub_refs(child, kept_pointers)
                    continue
                root.get_child_elements().remove(child)
                removed_other += 1
                continue
            if tag in _KEEP_TOP_TAGS:
                continue
            root.get_child_elements().remove(child)
            removed_other += 1
        LOG.info(
            "changes-only: kept %d INDI / %d FAM, dropped %d INDI / %d other",
            len(kept_indi),
            len(kept_fam),
            removed_indi,
            removed_other,
        )

    @staticmethod
    def _collect_changed_indi(root: Element) -> set[str]:
        kept: set[str] = set()
        for child in root.get_child_elements():
            if child.get_tag() != "INDI":
                continue
            pointer: str = child.get_pointer()
            if not pointer:
                continue
            if _has_est_band_or_bare_deat(child):
                kept.add(pointer)
        return kept

    @staticmethod
    def _families_with_kept_member(root: Element, kept_indi: set[str]) -> set[str]:
        fams: set[str] = set()
        for child in root.get_child_elements():
            if child.get_tag() != "FAM":
                continue
            pointer: str = child.get_pointer()
            if not pointer:
                continue
            for grandchild in child.get_child_elements():
                if grandchild.get_tag() in ("HUSB", "WIFE", "CHIL"):
                    val: str = grandchild.get_value()
                    if val in kept_indi:
                        fams.add(pointer)
                        break
        return fams

    @staticmethod
    def _strip_dangling_sub_refs(record: Element, kept_pointers: set[str]) -> None:
        for child in list(record.get_child_elements()):
            tag: str = child.get_tag()
            if tag not in _DROP_SUB_TAGS:
                continue
            if tag in ("FAMC", "FAMS", "HUSB", "WIFE", "CHIL"):
                value: str = child.get_value() or ""
                ref = value.split()
                if ref and ref[0] in kept_pointers:
                    continue
            record.get_child_elements().remove(child)


def _has_est_band_or_bare_deat(individual: Element) -> bool:
    """Return True iff *individual* has an EST-band birth date or a bare DEAT."""
    for child in individual.get_child_elements():
        tag: str = child.get_tag()
        if tag == "BIRT":
            _date_value = ""
            for gc in child.get_child_elements():
                if gc.get_tag() == "DATE":
                    _date_value = (gc.get_value() or "").strip()
                    break
            _v_lower = _date_value.lower()
            if _v_lower.startswith("est "):
                return True
        elif tag == "DEAT":
            # Bare: a DEAT child, but no DATE grandchild attached to it.
            has_date = any(gc.get_tag() == "DATE" for gc in child.get_child_elements())
            if not has_date:
                return True
    return False
