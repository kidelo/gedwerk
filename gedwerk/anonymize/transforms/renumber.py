"""Renumber INDI and FAM pointers to contiguous sequences.

Applies to a *finalised* tree: records are present, references are
consistent, and names have been anonymised but not yet pointer-suffixed.
Runs **after** orphaned-record cleanup and **before** the pointer-suffix
step, so the suffix carries the new pointer and the report's pointer column
already reflects the renumbered ids.

Only top-level `INDI` and `FAM` records are renumbered (that is the
*lineage tree*; `OBJE`/`HEAD` references are kept as-is — `SUBM` records are
deleted by the sensitive-data sweep).  When all
existing ids are already contiguous (the common case after the first run),
the transformer is a no-op so the pipeline stays byte-idempotent.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .base import PipelineContext, Transformer

if TYPE_CHECKING:
    from gedcom.element.element import Element

LOG = logging.getLogger(__name__)

# python-gedcom keeps the pointer in a name-mangled private attribute; the
# class exposes only `get_pointer` (a read-only view).  Mutating through the
# mangled name is the only way to change it without serialising and re-parsing.
_SET_POINTER = "_Element__pointer"


def _rewrite_pointer_value(value: str, new: dict[str, str]) -> str | None:
    """Return the rewritten reference value, or ``None`` when *value* holds no
    pointer that needs rewriting.

    Only the **first** ``@pointer@`` token is matched against the old→new map —
    so a reference with a trailing inline name (``@I7@ /Jane Smith/``) is
    correctly rewritten to the new pointer while the inline name is preserved.
    A pointer embedded later in the value (not a reference line) is left alone.
    """
    tokens = value.split(None, 1) if value else []
    if not tokens:
        return None
    first = tokens[0]
    if first not in new:
        return None
    rest = tokens[1] if len(tokens) == 2 else ""
    return new[first] + (f" {rest}" if rest else "")


class RenumberIdsTransformer(Transformer):
    """Renumber INDI/FAM records to contiguous ``@I1..@In`` / ``@F1..@Fm``."""

    def transform(self, root: Element, ctx: PipelineContext) -> None:
        ind = [c for c in root.get_child_elements() if c.get_tag() == "INDI"]
        fam = [c for c in root.get_child_elements() if c.get_tag() == "FAM"]

        new: dict[str, str] = {el.get_pointer(): f"@I{n}@" for n, el in enumerate(ind, start=1)}
        new.update({el.get_pointer(): f"@F{n}@" for n, el in enumerate(fam, start=1)})

        if all(old == new_val for old, new_val in new.items()):
            LOG.debug("renumber: ids already contiguous, no-op")
            return

        for el in root.get_child_elements():
            _rewrite_pointers_recursive(el, new)

        for el in ind + fam:
            old = el.get_pointer()
            if old in new:
                object.__setattr__(el, _SET_POINTER, new[old])

        ctx.private_individuals = {new.get(p, p) for p in ctx.private_individuals}
        ctx.records = {el.get_pointer(): el for el in root.get_child_elements() if el.get_pointer()}
        LOG.info("renumber: %d INDI + %d FAM records", len(ind), len(fam))


def _rewrite_pointers_recursive(el: Element, new: dict[str, str]) -> None:
    for ch in el.get_child_elements():
        value = ch.get_value() or ""
        if value:
            rewritten = _rewrite_pointer_value(value, new)
            if rewritten is not None:
                ch.set_value(rewritten)
        _rewrite_pointers_recursive(ch, new)
