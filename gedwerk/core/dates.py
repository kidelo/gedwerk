"""Parsing of GEDCOM dates for privacy calculations.

Only a birth *year* is needed to evaluate the privacy rules.  GEDCOM dates
look like ``1 JAN 1950``, ``ABT 1950``, ``BEF 1900``, or partial years such as
``195_``.  For partial years the OLDEST possible year is used for the age
calculation (unknown digits become ``0``: ``195_`` -> 1950, ``19__`` -> 1900,
a range of partial years the smallest one), so a person is assumed
as old as plausibly derivable from the record.
"""

from __future__ import annotations

import re

_YEAR_RE = re.compile(r"\b(\d{4})\b")

# e.g. "195_", "19__", "1_5_".
_PARTIAL_YEAR_RE = re.compile(r"\b[\d_]{4}\b")

# A definite day + month + year (e.g. "12 JAN 1927" or "12 1 1927").
_FULL_DATE_RE = re.compile(r"\b\d{1,2}\s+(\D{3}|\d{1,2})\s+\d{4}\b")

# GEDCOM approximate markers (ABT / EST / CAL) at the start of a date value.
_APPROX_RE = re.compile(r"^\s*(ABT|EST|CAL)\b", re.IGNORECASE)


def extract_year(date_value: str) -> int | None:
    """Return the year used for privacy calculations from a GEDCOM date value.

    Returns ``None`` when no usable year can be derived (missing or malformed
    dates fall through safely).
    """
    if not date_value:
        return None

    # Prefer explicit four-digit years.  A range of four-digit years (e.g.
    # "BET 1940 AND 1942") resolves to the SMALLEST year — the same oldest-
    # possible-year rule as the partial-year case below.
    years = [int(y) for y in _YEAR_RE.findall(date_value)]
    if years:
        return min(years)

    # Fall back to partial four-digit years; unknown digits become 0, giving
    # the OLDEST possible year.
    # "195_" -> 1950, "19__" -> 1900, "1_5_" -> 1050.  A range of partial
    # years uses the SMALLEST one (the oldest plausible birth year overall).
    years = [int(token.replace("_", "0")) for token in _PARTIAL_YEAR_RE.findall(date_value)]
    if years:
        return min(years)

    return None


def classify_birth_date(date_value: str | None) -> str:
    """Classify a birth ``DATE`` value by precision (for statistics).

    Returns one of:

    * ``"full"`` — a definite day, month and year (``12 JAN 1927``, ``12 1 1927``).
    * ``"approximate"`` — prefixed ``ABT``/``EST``/``CAL``.
    * ``"partial"`` — a 4-digit token with one or more ``_`` placeholders
      (``195_``, ``19__``, ``1_5_``).
    * ``"missing"`` — no usable year and not full or approximate.
    """
    if not date_value or not date_value.strip():
        return "missing"
    if _APPROX_RE.match(date_value):
        return "approximate"
    if any("_" in token for token in _PARTIAL_YEAR_RE.findall(date_value)):
        return "partial"
    if extract_year(date_value) is not None:
        return "full"
    return "missing"
