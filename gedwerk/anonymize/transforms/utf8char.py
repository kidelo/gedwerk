"""Normalise the ``HEAD/CHAR`` line of the *privacy* output to ``UTF-8``.

The output file is always written as UTF-8, so the declared character set
must match.  The line is replaced in place when it exists (idempotent), or
added when the source file has no ``CHAR`` line at all.  Annotate mode never
runs this transformer: its 1:1 passthrough promise means ``HEAD`` is left
untouched.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .base import PipelineContext, Transformer

if TYPE_CHECKING:
    from gedcom.element.element import Element

LOG = logging.getLogger(__name__)


class Utf8CharTransformer(Transformer):
    """Set ``HEAD/CHAR UTF-8`` so the declared charset matches the output file."""

    def transform(self, root: Element, ctx: PipelineContext) -> None:
        for child in root.get_child_elements():
            if child.get_tag() != "HEAD":
                continue
            for grandchild in list(child.get_child_elements()):
                if grandchild.get_tag() == "CHAR":
                    grandchild.set_value("UTF-8")
                    return
            child.new_child_element("CHAR", "", "UTF-8")
            return
        LOG.debug("utf8-char: HEAD record missing; CHAR line not set")
