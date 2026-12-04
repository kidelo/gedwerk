"""Tests for deterministic name initialisation."""

from __future__ import annotations

import pytest

from gedwerk.core.names import add_uuid_suffix, to_initials


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("John Michael Smith", "J.M.S."),
        ("John Smith", "J.S."),
        ("Smith, John", "J.S."),
        ("John /Smith/", "J.S."),
        ("/Smith/", "S."),
        ("John", "J."),
        ("Mary-Jane Smith", "M.S."),
        # Unusable names -> exactly "private".
        ("", "private"),
        ("   ", "private"),
        ("/ /", "private"),
        ("////", "private"),
        ("...", "private"),
        ("_", "private"),
        # Different spellings still map to the same initials (determinism).
        ("john michael smith", "J.M.S."),
    ],
)
def test_to_initials(name, expected) -> None:
    assert to_initials(name) == expected


def test_deterministic() -> None:
    assert to_initials("John Michael Smith") == to_initials("john michael smith")


@pytest.mark.parametrize(
    ("name", "pointer", "expected"),
    [
        # Surname bracketed (GEDCOM canonical form) gets the suffix on the surname.
        ("John Michael /Smith/", "@I1@", "John Michael /Smith[@I1@]/"),
        ("/Smith/", "@I2@", "/Smith[@I2@]/"),
        ("John Smith", "@I3@", "John Smith[@I3@]"),
        ("Smith, John", "@I4@", "Smith[@I4@], John"),
        ("O'Brien, Mary Ann", "@I5@", "O'Brien[@I5@], Mary Ann"),
        # Initialised fallbacks.
        ("J.S.", "@I6@", "J.S.[@I6@]"),
        ("private", "@I7@", "private[@I7@]"),
        ("S.", "@I8@", "S.[@I8@]"),
        # Unusable / empty names are returned unchanged.
        ("", "@I9@", ""),
    ],
)
def test_add_uuid_suffix(name, pointer, expected) -> None:
    assert add_uuid_suffix(name, pointer) == expected


def test_add_uuid_suffix_idempotent() -> None:
    once = add_uuid_suffix("John Michael /Smith/", "@I1@")
    assert add_uuid_suffix(once, "@I1@") == once


def test_add_uuid_suffix_preserves_multiple_records() -> None:
    a = add_uuid_suffix("John Michael /Smith/", "@I1@")
    b = add_uuid_suffix("John Michael /Smith/", "@I2@")
    assert a != b


def test_to_initials_stable_on_already_anonymized() -> None:
    # A previous run's output (initials + pointer) must not gain the pointer's
    # letters when re-processed; the base comes back unchanged.
    assert to_initials("A.B.C.[@I2@]") == "A.B.C."
    assert to_initials("U.[@I9@]") == "U."
    assert to_initials("private[@I9@]") == "private"
    assert to_initials("private") == "private"


def test_to_initials_still_initialises_plain_names() -> None:
    # Regression guard: the idempotency fix must not stop normal initialisation.
    assert to_initials("Aaron Benedict Conrad /Doe/") == "A.B.C.D."
    assert to_initials("John Smith") == "J.S."
    assert to_initials("John") == "J."
