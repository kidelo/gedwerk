"""Tests for the pure core.date helpers (no ``gedcom`` import required)."""

from __future__ import annotations

from gedwerk.core.dates import classify_birth_date, extract_year


def test_extract_year_full_date() -> None:
    assert extract_year("12 JAN 1927") == 1927
    assert extract_year("ABT 1950") == 1950
    assert extract_year("1950") == 1950


def test_extract_year_range_uses_smallest() -> None:
    assert extract_year("BET 1940 AND 1942") == 1940
    assert extract_year("FROM 1901 TO 1905") == 1901


def test_extract_year_partial_oldest() -> None:
    assert extract_year("195_") == 1950
    assert extract_year("19__") == 1900
    assert extract_year("1_5_") == 1050


def test_extract_year_missing() -> None:
    assert extract_year("") is None
    assert extract_year(None) is None


def test_classify_birth_date_full() -> None:
    assert classify_birth_date("12 JAN 1927") == "full"
    assert classify_birth_date("12 1 1927") == "full"
    assert classify_birth_date("1950") == "full"


def test_classify_birth_date_approximate() -> None:
    assert classify_birth_date("ABT 1950") == "approximate"
    assert classify_birth_date("EST 1940") == "approximate"
    assert classify_birth_date("CAL 1930") == "approximate"


def test_classify_birth_date_partial() -> None:
    assert classify_birth_date("195_") == "partial"
    assert classify_birth_date("19__") == "partial"


def test_classify_birth_date_missing() -> None:
    assert classify_birth_date("") == "missing"
    assert classify_birth_date(None) == "missing"
    assert classify_birth_date("   ") == "missing"
