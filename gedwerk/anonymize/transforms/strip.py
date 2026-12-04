"""Sweep of sensitive data from every INDI and FAM record, and from `HEAD`.

Applies to *all* individuals and families (private ones are stripped even more
aggressively by the individual transformer).  For every ``INDI`` and ``FAM``
record, at every nesting level:

* tags in :data:`_DROP_TAGS` are removed, and so is any custom tag whose name
  starts with ``_`` (software-specific free-form data);
* ``ADDR`` / ``RESI`` blocks are reduced to their single ``CITY`` sub-line; a
  block without a ``CITY`` line (e.g. a single-line street address) is removed
  wholesale, since the street cannot be carved out in a reliable way.
* ``FACI`` (media file reference) and its ``FMIT`` sibling are dropped —
  they carry file paths and media metadata that identify the author's
  machine and the original project, even when no ``OBJE`` record survives.

The ``HEAD`` record is reduced to neutral format metadata only: ``CHAR``,
``DATE`` (with its ``TIME``) and ``GEDC`` (with its ``VERS``/``FORM``) survive;
the program citation (``SOUR`` + ``NAME``/``VERS``/``CORP``), ``COPR``, ``FILE``,
the ``SUBM`` reference, free-text ``NOTE`` and every ``_``-custom line are all
removed, since they identify the author or the project.

Top-level ``NOTE`` records (``0 @N1@ NOTE``), ``SOUR`` records
(``0 @S1@ SOUR``), and ``SUBM`` records (``0 @U1@ SUBM``) all carry
personal information (submitter name, e-mail, free-text notes) and are
deleted entirely.  ``OBJE`` records become unreferenced after the sweep
and are removed by the orphan pass.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .base import PipelineContext, Transformer

if TYPE_CHECKING:
    from gedcom.element.element import Element

LOG = logging.getLogger(__name__)

# Tags that must never survive on a kept individual or family.  Covers contact
# details, government/ID numbers, identifiers, health and education facts,
# sensitive life events, software bookkeeping, and the HEAD-level identity
# lines (copyright, source file name, submitter reference).
_DROP_TAGS = frozenset(
    {
        "ALIA",
        "ASSO",
        "BAPM",
        "BURI",
        "CAUS",
        "CHAN",
        "CENS",
        "CHR",
        "COPR",
        "CONF",
        "CREM",
        "EMAIL",
        "EDUC",
        "EMIG",
        "EVEN",
        "FACI",
        "FACT",
        "FAX",
        "FILE",
        "FMIT",
        "IMMI",
        "IDNO",
        "LANG",
        "LINK",
        "NATI",
        "NCHI",
        "NICK",
        "NMR",
        "NOTE",
        "OBJE",
        "OCCU",
        "PHON",
        "PROB",
        "REFN",
        "RFEM",
        "RELI",
        "ROLE",
        "RIN",
        "SOUR",
        "SSN",
        "SUBM",
        "TITL",
        "WWW",
    }
)

# Blocks reduced to their CITY sub-line only.
_CITY_TAGS = frozenset({"ADDR", "RESI"})


def _reduce_to_city(element: Element) -> bool:
    """Strip every sub-line of an ADDR/RESI block except ``CITY``.

    Returns True when a ``CITY`` sub-line remained, False when the block has no
    city (and should therefore be dropped by the caller).
    """
    for child in list(element.get_child_elements()):
        if child.get_tag() != "CITY":
            element.get_child_elements().remove(child)
    return any(child.get_tag() == "CITY" for child in element.get_child_elements())


def _sweep(element: Element) -> None:
    """Recursively remove sensitive data from every level below *element*."""
    for child in list(element.get_child_elements()):
        tag = child.get_tag()
        if tag in _DROP_TAGS or tag.startswith("_"):
            element.get_child_elements().remove(child)
        elif tag in _CITY_TAGS:
            if not _reduce_to_city(child):
                element.get_child_elements().remove(child)
        else:
            _sweep(child)


# Neutral format metadata that may legitimately remain under ``HEAD``; anything
# else (program citation, copyright, file name, submitter reference, notes and
# custom lines) identifies the author or the project and is stripped.
_HEAD_KEEP_TAGS = frozenset({"CHAR", "DATE", "GEDC"})


def _sweep_head(head: Element) -> None:
    """Reduce the ``HEAD`` record to neutral format metadata only."""
    for child in list(head.get_child_elements()):
        if child.get_tag() not in _HEAD_KEEP_TAGS:
            head.get_child_elements().remove(child)


class SensitiveDataTransformer(Transformer):
    """Sweep sensitive data from every INDI/FAM record and from ``HEAD``, and
    delete top-level NOTE, SOUR, SUBM, REPO and ``_``-custom records."""

    def transform(self, root: Element, ctx: PipelineContext) -> None:
        removed_records = 0
        for child in list(root.get_child_elements()):
            tag = child.get_tag()
            if tag in {"NOTE", "SOUR", "SUBM", "REPO"} or tag.startswith("_"):
                root.get_child_elements().remove(child)
                removed_records += 1
            elif tag in {"INDI", "FAM"}:
                _sweep(child)
            elif tag == "HEAD":
                _sweep_head(child)
        LOG.debug(
            "swept sensitive data (removed %d top-level NOTE/SOUR/SUBM records)", removed_records
        )
