"""Removal of orphaned OBJE records.

After the note/media stripping and family-deletion passes, some top-level
``OBJE`` records (``0 @O1@ OBJE``) may no longer be referenced by any surviving
INDI or FAM record.  To avoid leaking file paths and dangling pointers, this
transformer removes those orphaned OBJE records.  OBJE records that are still
referenced from any surviving record are left in place.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import PipelineContext, Transformer

if TYPE_CHECKING:
    from gedcom.element.element import Element


def _collect_obje_references(root: Element) -> set[str]:
    """Return every @Ox@ pointer still referenced anywhere under *root*."""
    refs: set[str] = set()

    def walk(element: Element) -> None:
        for child in element.get_child_elements():
            if child.get_tag() == "OBJE" and child.get_value():
                refs.add(child.get_value())
            walk(child)

    for child in root.get_child_elements():
        walk(child)
    return refs


class RemoveOrphanedRecordsTransformer(Transformer):
    """Remove top-level OBJE records that are no longer referenced."""

    def transform(self, root: Element, ctx: PipelineContext) -> None:
        referenced = _collect_obje_references(root)
        for child in list(root.get_child_elements()):
            if child.get_tag() != "OBJE" or not child.get_pointer():
                continue
            if child.get_pointer() in referenced:
                continue
            root.get_child_elements().remove(child)
