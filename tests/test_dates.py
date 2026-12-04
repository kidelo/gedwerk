"""Tests for GEDCOM date extraction (privacy years)."""

from __future__ import annotations

import pytest

from gedwerk.core.dates import extract_year


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1 JAN 1950", 1950),
        ("12 AUG 1927", 1927),
        ("ABT 1952", 1952),
        ("BEF 1900", 1900),
        ("AFT 1922", 1922),
        ("BET 1940 AND 1942", 1940),
        ("FROM 1901 TO 1905", 1901),
        ("1950", 1950),
        # Partial years: unknown digits become 0 -> the OLDEST possible year.
        ("195_", 1950),
        ("192_", 1920),
        ("19__", 1900),
        ("1_52", 1052),
        # A range of partial years uses the SMALLEST (oldest) year.
        ("BET 19_0 AND 19_2", 1900),
        ("19__ OR 195_", 1900),
        # Malformed / missing values fall through safely.
        ("", None),
        ("   ", None),
        ("JAN", None),
        ("ABT", None),
        ("not a date at all", None),
        (None, None),
    ],
)
def test_extract_year(value, expected) -> None:
    assert extract_year(value) == expected
