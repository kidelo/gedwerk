"""Add a neutral German NOTE to the ``HEAD`` record disclosing that some birth
years in this file were estimated by ``gedwerk`` (annotate / 1:1 mode).

The note is a single fixed line (no personal data, no pointer values, no dates)
so it is safe to ship.  It is **idempotent**: a second run sees the same
sentinel substring already present in the NOTE and leaves it alone.

The note is deliberately neutral in wording ("teilweise geschätzt") so it does
not overstate — only *some* birth years may be estimates, and the estimator
itself only fills missing years.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import PipelineContext, Transformer

if TYPE_CHECKING:
    from gedcom.element.element import Element

# Distinctive substring used to detect "a gedwerk EST note is already present"
# in a HEAD/NOTE value, independent of the exact version string.  Any NOTE line
# containing this phrase is left untouched so double runs are idempotent.
_SENTINEL = "geschätzt (EST"


class ProvenanceNoteTransformer(Transformer):
    """Insert a single German provenance NOTE into the HEAD record (if absent)."""

    def __init__(self, notice: str) -> None:
        self._notice = notice

    def transform(self, root: Element, ctx: PipelineContext) -> None:
        head = self._find_or_create_head(root)
        for child in list(head.get_child_elements()):
            if child.get_tag() == "NOTE" and _SENTINEL in (child.get_value() or ""):
                return
        head.new_child_element("NOTE", value=self._notice)

    @staticmethod
    def _find_or_create_head(root: Element) -> Element:
        for child in root.get_child_elements():
            if child.get_tag() == "HEAD":
                return child
        head: Element = root.new_child_element("HEAD")
        # Move to the very front of the top-level list so it precedes INDI /
        # FAM etc. (HEAD must come before the record section per GEDCOM spec).
        children = root.get_child_elements()
        children.remove(head)
        children.insert(0, head)
        return head
