"""Family-level privacy transformers.

Runs after every individual transformer.  When *any* member of a family —
a spouse (``HUSB``/``WIFE``) or a child (``CHIL``) — is a private
individual, the family record is kept (the record itself is structural data
- removing it would orphan every child and spouse of that family) but every
free-text value (event fields, top-level IDNO/NOTE/...) is blanked so no
personal data survives.  Tying the trigger to *any* private member (not just
the spouses) closes the leak where a family whose only private member is a
child would otherwise keep, e.g., its free-text MARR date.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import PipelineContext, Transformer

if TYPE_CHECKING:
    from gedcom.element.element import Element

# Structural / reference-only family lines are never blanked (they hold pointer
# references, not free text).
_NO_SCRUB = {"HUSB", "WIFE", "CHIL"}


def _pointer_token(value: str) -> str:
    """Extract the @pointer@ token (first token) from a HUSB/WIFE/CHIL value.

    Real GEDCOM files sometimes carry an inline name after the pointer
    (e.g. ``@I1@ /Jane Smith/``); only the pointer is a structural reference."""
    tokens = value.split()
    if tokens and tokens[0].startswith("@"):
        return tokens[0]
    return value.strip()


def _member_pointers(family: Element) -> list[str]:
    """Return the pointer of every HUSB / WIFE / CHIL structural line."""
    pointers: list[str] = []
    for child in family.get_child_elements():
        if child.get_tag() in _NO_SCRUB:
            pointers.append(_pointer_token(child.get_value() or ""))
    return pointers


class FamilyTransformer(Transformer):
    """Apply the family privacy rules."""

    def transform(self, root: Element, ctx: PipelineContext) -> None:
        for child in list(root.get_child_elements()):
            if child.get_tag() != "FAM":
                continue
            members = _member_pointers(child)
            if not members:
                continue

            if any(ctx.is_private(p) for p in members):
                self._scrub_event_fields(child)

    @staticmethod
    def _scrub_event_fields(family: Element) -> None:
        """Blank every free-text value under the family, at any depth.

        HUSB/WIFE/CHIL (structural pointer lines): keep the @pointer@ token,
        strip any inline name text that follows it.

        All other family children (MARR, IDNO, top-level NOTE, …): the line's
        own value is replaced with ``"private"`` and *every* descendant value
        (DATE, PLAC, CONT, CONC, …) is also cleared, so continuation lines
        at any nesting level do not leak.
        """

        def _blank(elem: Element) -> None:
            if elem.get_value().strip():
                elem.set_value("private")
            for child in elem.get_child_elements():
                _blank(child)

        for child in family.get_child_elements():
            if child.get_tag() in _NO_SCRUB:
                ptr = _pointer_token(child.get_value() or "")
                if ptr != (child.get_value() or "").strip():
                    child.set_value(ptr)
            else:
                _blank(child)
