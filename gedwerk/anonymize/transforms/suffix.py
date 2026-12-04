"""Attach the record pointer (e.g. ``@I3@``) of private individuals to a
standard ``REFN`` line.

Runs **after** the individual transformer (so we know which records were decided
private), **after** the family/orphan cleanup, and — when enabled — **after**
:mod:`renumber` (so the ``REFN`` carries the *final* pointer, not the original).

The pointer is written as a top-level ``REFN`` sub-line of the record rather than
being embedded in the ``NAME`` value.  A name like ``J.M.S.`` stays a clean,
parseable GEDCOM name (``GIVN``/``SURN`` sub-lines intact) that downstream
programs can sort, match and re-merge on, while the ``REFN`` line still keeps
otherwise-identical anonymized names distinguishable for tracking.  Re-running is
idempotent: the individual transformer strips a previous run's ``REFN`` (it is not
a kept tag) and the first ``REFN`` is replaced when present, so the second run is
byte-identical.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import PipelineContext, Transformer

if TYPE_CHECKING:
    from gedcom.element.element import Element


class UuidSuffixTransformer(Transformer):
    """Write each private individual's pointer to a ``REFN`` line (never the NAME)."""

    def transform(self, root: Element, ctx: PipelineContext) -> None:
        for child in root.get_child_elements():
            if child.get_tag() != "INDI":
                continue
            pointer = child.get_pointer()
            if not pointer or not ctx.is_private(pointer):
                continue
            refn = (pointer or "").strip().strip("@")
            if not refn:
                continue
            existing = None
            for sub in child.get_child_elements():
                if sub.get_tag() == "REFN":
                    existing = sub
                    break
            if existing is not None:
                existing.set_value(refn)
            else:
                child.new_child_element("REFN", value=refn)
