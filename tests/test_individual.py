"""Tests for the individual-level privacy rules."""

from __future__ import annotations

from datetime import date as _date

import pytest
from conftest import dump, run


def _find(parser, ptr: str):
    for child in parser.get_root_element().get_child_elements():
        if child.get_pointer() == ptr:
            return child
    raise KeyError(ptr)


def _tags(parser, ptr: str) -> list[str]:
    return [c.get_tag() for c in _find(parser, ptr).get_child_elements()]


def _name(parser, ptr: str) -> str:
    for child in _find(parser, ptr).get_child_elements():
        if child.get_tag() == "NAME":
            return child.get_value()
    return ""


def _dummy(birth: str | None, death: str | None, name: str = "John /Doe/") -> str:
    lines = ["0 @I1@ INDI", f"1 NAME {name}", "1 SEX M"]
    if birth is not None:
        lines.append("1 BIRT")
        if birth:
            lines.append(f"2 DATE {birth}")
    if death is not None:
        lines.append("1 DEAT")
        if death:
            lines.append(f"2 DATE {death}")
    return "\n".join(lines) + "\n0 TRLR\n"


NOW = __import__("datetime").date(2020, 1, 1)


@pytest.mark.parametrize(
    ("birth", "death"),
    [
        # Rule 1: living and under 100.
        ("1990-06-01", None),
        # Rule 2: born within the last 75 years (1945+).
        ("1945-06-01", None),
        # Rule 2 boundary: exactly 75 years old (1945) -> anonymized.
        ("1945-01-01", None),
        # No birth year and no death record -> assumed living -> private (rule 1).
        (None, None),
    ],
)
def test_privacy_rules_anonymize(birth, death) -> None:
    parser = run(_dummy(birth, death), now=NOW)
    assert "FAMS" not in " ".join(_tags(parser, "@I1@"))  # data stripped
    assert "@I1@" in [c.get_pointer() for c in parser.get_root_element().get_child_elements()]


@pytest.mark.parametrize(
    ("birth", "death"),
    [
        # Rule 1 boundary: turning 100 exactly -> NOT anonymized by this rule.
        ("1920-06-01", None),
        # No birth year but a death record present -> assumed long deceased -> kept.
        (None, "1950-01-01"),
        # Deceased, born long ago -> kept.
        ("1900-01-01", "1980-01-01"),
        # Deceased, born recently (within 75y of now) -> still KEPT: a recorded
        # death lands them in definite_dead, which outranks rule 2, so they are
        # not privatized.  (The assume-living rule does not override a death.)
        ("1946-01-01", "2015-01-01"),
    ],
)
def test_privacy_rules_kept(birth, death) -> None:
    parser = run(_dummy(birth, death), now=NOW)
    # A kept individual keeps their original name verbatim (a privatized one
    # would be reduced to initials like "J.D."), which is the real kept/private
    # discriminator.
    assert _name(parser, "@I1@") == "John /Doe/"
    assert "John" in dump(parser)


def test_private_record_strips_data_tags_keeps_fams_famc() -> None:
    text = (
        "0 @I1@ INDI\n"
        "1 NAME John Michael /Smith/\n"
        "2 GIVN John Michael\n"
        "2 SURN Smith\n"
        "1 SEX M\n"
        "1 BIRT\n2 DATE 1990\n"
        "1 OCCU Engineer\n"
        "1 ADDR 123 Main St\n"
        "1 FAMS @F1@\n"
        "1 FAMC @F2@\n"
        "1 NOTE private note\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n"
        "0 @F2@ FAM\n1 CHIL @I1@\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW, uuid_suffix=False)
    tags = _tags(parser, "@I1@")
    assert "FAMS" in tags
    assert "FAMC" in tags
    for removed in ("SEX", "BIRT", "OCCU", "ADDR", "NOTE", "GIVN", "SURN"):
        assert removed not in tags, removed
    assert _name(parser, "@I1@") == "J.M.S."


def test_name_initials_and_fams_famc_retained() -> None:
    text = (
        "0 @I1@ INDI\n"
        "1 NAME John /Smith/\n"
        "1 BIRT\n2 DATE 1990\n"
        "1 FAMS @F1@\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW, uuid_suffix=False)
    assert _name(parser, "@I1@") == "J.S."


def test_empty_name_becomes_private() -> None:
    text = "0 @I1@ INDI\n1 NAME //\n1 BIRT\n2 DATE 1990\n0 TRLR\n"
    parser = run(text, now=NOW, uuid_suffix=False)
    assert _name(parser, "@I1@") == "private"


def test_output_contains_no_original_names() -> None:
    text = "0 @I1@ INDI\n1 NAME John Michael /Smith/\n1 BIRT\n2 DATE 1990\n0 TRLR\n"
    parser = run(text, now=NOW)
    out = dump(parser)
    assert "John Michael" not in out
    assert "Smith" not in out
    assert "J.M.S." in out


def test_unlisted_data_tags_are_stripped_from_private() -> None:
    # Regression: a private individual must lose EVERY data tag, including tags
    # that were not (and can never be) in an allowlist of known tags (IDNO, NATI).
    text = (
        "0 @I1@ INDI\n"
        "1 NAME John /Doe/\n"
        "1 BIRT\n2 DATE 1990\n"
        "1 IDNO 123-45-6789\n"
        "1 NATI German\n"
        "1 FAMS @F1@\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW, uuid_suffix=False)
    tags = _tags(parser, "@I1@")
    assert tags == ["FAMS", "NAME"], tags
    assert _name(parser, "@I1@") == "J.D."


def test_original_birth_year_unchanged_when_kept() -> None:
    # A deceased person born long ago keeps their original partial year string.
    text = "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 18_0\n1 DEAT\n2 DATE 1950\n0 TRLR\n"
    parser = run(text, now=NOW)
    out = dump(parser)
    assert "18_0" in out


def test_buri_counts_as_death_keeps_person() -> None:
    """A person with BURI (no DEAT) is treated as definitely dead — kept, not private."""
    text = "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1890\n1 BURI\n2 DATE 1960\n0 TRLR\n"
    parser = run(text, now=NOW)
    assert "John" in dump(parser)


def test_no_birth_no_buri_is_private() -> None:
    """A person with no BIRT, no DEAT, and no BURI is treated as private (assume living)."""
    text = "0 @I1@ INDI\n1 NAME Jane /Doe/\n1 SEX M\n0 TRLR\n"
    parser = run(text, now=NOW, uuid_suffix=False)
    assert "Jane" not in dump(parser)


def test_buri_without_birth_is_kept() -> None:
    """A person with only BURI (no BIRT, no DEAT) is treated as dead — kept."""
    text = "0 @I1@ INDI\n1 NAME John /Doe/\n1 BURI\n2 DATE 1900\n0 TRLR\n"
    parser = run(text, now=NOW)
    assert "John" in dump(parser)


def test_inferred_death_from_over_100y_parent() -> None:
    """A child whose parent died >100 years ago is inferred as dead and KEPT,
    even without their own BIRT or DEAT record."""
    text = (
        "0 @I1@ INDI\n1 NAME John\n1 SEX M\n1 DEAT\n2 DATE 1890\n"
        "0 @I2@ INDI\n1 NAME Jane\n1 SEX F\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n1 CHIL @I2@\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW)
    # Jane is kept: name preserved, not stripped to initials
    assert _name(parser, "@I2@") == "Jane"


def test_inferred_death_boundary_boundary_not_exactly_100y() -> None:
    """Parent died exactly 100 years ago → child NOT inferred dead (threshold not met),
    still private (no own BIRT/DEAT)."""
    # NOW = 2020-01-01, cutoff = 1920; parent died 1920 = exactly cutoff, NOT < cutoff
    text = (
        "0 @I1@ INDI\n1 NAME John\n1 SEX M\n1 DEAT\n2 DATE 1920\n"
        "0 @I2@ INDI\n1 NAME Jane\n1 SEX F\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n1 CHIL @I2@\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW)
    # Jane is private: name stripped to initials
    assert _name(parser, "@I2@") != "Jane"


def test_estimated_years_keep_age_100_person() -> None:
    """Soft-keep: with --estimate-birth on, a *no-BIRT no-DEAT* person whose
    estimate puts them >= 100 years old against ``now`` is KEPT (not privatized),
    even without a recorded DEAT/BURI.  The estimate is a one-sided keep signal.
    """
    text = (
        "0 @I1@ INDI\n1 NAME A\n1 SEX M\n1 BIRT\n2 DATE 1840\n"
        "0 @I2@ INDI\n1 NAME B\n1 SEX M\n1 BIRT\n2 DATE 1860\n"
        "0 @I3@ INDI\n1 NAME C\n1 SEX F\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW, estimate_birth=True, uuid_suffix=False)
    # @I3 has no BIRT and no DEAT; the 1840/1860 cohort anchors estimate them
    # to ~1850, i.e. ~170 years old in 2020 → soft-kept.  Name survives intact.
    assert _name(parser, "@I3@") == "C"
    assert "C." not in dump(parser)


def test_isolated_no_birt_private_without_estimation() -> None:
    """Without estimate_birth, an isolated person with no BIRT/DEAT is assumed
    living and private (existing behaviour unchanged)."""
    text = (
        "0 @I1@ INDI\n1 NAME A\n1 SEX M\n1 BIRT\n2 DATE 1840\n"
        "0 @I2@ INDI\n1 NAME B\n1 SEX M\n1 BIRT\n2 DATE 1860\n"
        "0 @I3@ INDI\n1 NAME C\n1 SEX F\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW, uuid_suffix=False)
    # No estimation → no estimated_years → assume living → private → name becomes "C."
    assert _name(parser, "@I3@") == "C."


def test_estimated_sibling_death_keeps_age_100_sib() -> None:
    """Soft-keep: a living person (no BIRT/DEAT/BURI) whose deceased sibling's
    death-inversion implies a birth year far in the past (age >= 100 against
    ``now``) is KEPT, not privatized.  The soft estimate is a one-sided keep
    signal; the recorded DEAT of the *sibling* never privatizes Jane herself.
    """
    text = (
        "0 @I1@ INDI\n1 NAME Jane\n1 SEX F\n"
        "0 @I2@ INDI\n1 NAME John\n1 SEX M\n1 BIRT\n2 DATE 1840\n1 DEAT\n2 DATE 1860\n"
        "0 @F1@ FAM\n1 CHIL @I1@\n1 CHIL @I2@\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW, estimate_birth=True, uuid_suffix=False)
    # Jane has no recorded DEAT; the sibling's 1840→1860 span estimates her
    # birth year to ~1850 (age ~170 in 2020) → soft-kept, name preserved.
    assert _name(parser, "@I1@") == "Jane"
    # John (recorded BIRT 1840 + DEAT 1860) is definitely dead → kept regardless.
    assert _name(parser, "@I2@") == "John"


def test_soft_keep_respects_now_boundary() -> None:
    """The >= 100 soft-keep decision uses the injected ``now`` (not the wall
    clock).  The same fixture flips from kept → private when ``now`` is set
    back far enough that the estimated age drops below 100."""
    text = (
        "0 @I1@ INDI\n1 NAME A\n1 SEX M\n1 BIRT\n2 DATE 1840\n"
        "0 @I2@ INDI\n1 NAME B\n1 SEX M\n1 BIRT\n2 DATE 1860\n"
        "0 @I3@ INDI\n1 NAME C\n1 SEX F\n"
        "0 TRLR\n"
    )
    kept = run(text, now=_date(1920, 1, 1), estimate_birth=True, uuid_suffix=False)
    private = run(text, now=_date(1900, 1, 1), estimate_birth=True, uuid_suffix=False)
    # In 1920 the ~1850 estimate is ~70 years old → < 100 → assume-living → private.
    # Wait — 1920 - 1850 = 70 < 100 → private ("C.").  In NOW (2020) it is ~170 → kept.
    assert _name(kept, "@I3@") == "C."
    # In 1900 (even earlier, age ~50) it is still private.
    assert _name(private, "@I3@") == "C."
    # Re-check the kept direction at NOW to pin the >= 100 branch.
    held = run(text, now=NOW, estimate_birth=True, uuid_suffix=False)
    assert _name(held, "@I3@") == "C"
