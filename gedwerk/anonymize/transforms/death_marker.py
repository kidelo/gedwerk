"""Attach a bare death marker (``DEAT`` with no ``DATE``) to definite-dead
individuals who carry no death record of their own.

Used only in the ``annotate`` (1:1 passthrough) mode.  It is a *disclosure*-
only marker: it records "this person is believed dead" in the tree without
inventing a date and without removing any personal data.  It runs after the
individual transformers (so ``ctx.definite_dead`` is final) and is a no-op in
privacy mode (where ``ctx.definite_dead`` members are kept or stripped, not
marked).

Idempotent: a person who already has a ``DEAT`` or ``BURI`` record is skipped
(also a second run over an annotated tree is a no-op because ``DEAT`` now
exists).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import PipelineContext, Transformer

if TYPE_CHECKING:
    from gedcom.element.element import Element


class DeathMarkerTransformer(Transformer):
    """Add a bare ``DEAT`` line to definite-dead INDI records lacking one."""

    def transform(self, root: Element, ctx: PipelineContext) -> None:
        for child in list(root.get_child_elements()):
            if child.get_tag() != "INDI":
                continue
            pointer = child.get_pointer()
            if not pointer or pointer not in ctx.definite_dead:
                continue
            if self._has_death_or_burial(child):
                continue
            child.new_child_element("DEAT")

    @staticmethod
    def _has_death_or_burial(individual: Element) -> bool:
        return any(child.get_tag() in ("DEAT", "BURI") for child in individual.get_child_elements())
