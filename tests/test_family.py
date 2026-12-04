"""Tests for the family-level privacy rules (run after individual rules)."""

from __future__ import annotations

from conftest import dump, run


def _record(parser, ptr: str):
    for child in parser.get_root_element().get_child_elements():
        if child.get_pointer() == ptr:
            return child
    return None


def _pointers(parser) -> list[str]:
    return [c.get_pointer() for c in parser.get_root_element().get_child_elements()]


def _fam_marr_date(parser, fam_ptr: str):
    fam = _record(parser, fam_ptr)
    if fam is None:
        return None
    for child in fam.get_child_elements():
        if child.get_tag() == "MARR":
            for sub in child.get_child_elements():
                if sub.get_tag() == "DATE":
                    return sub.get_value()
    return None


def _has_dangling(parser) -> bool:
    pointers = set(_pointers(parser))
    ref_tags = {"FAMS", "FAMC", "HUSB", "WIFE", "CHIL"}
    for rec in parser.get_root_element().get_child_elements():
        for child in rec.get_child_elements():
            if child.get_tag() in ref_tags and child.get_value() not in pointers:
                return True
    return False


BASE = (
    "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1990\n1 FAMS @F1@\n"
    "0 @I2@ INDI\n1 NAME Jane /Doe/\n1 BIRT\n2 DATE 1992\n1 FAMS @F1@\n"
    "0 @I3@ INDI\n1 NAME Kid /Doe/\n1 BIRT\n2 DATE 2015\n1 FAMC @F1@\n"
    "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I2@\n1 CHIL @I3@\n"
    "1 MARR\n2 DATE 2013\n2 PLAC Boston\n2 SOUR @S1@\n"
    "0 @S1@ SOUR\n1 TITL A source\n"
    "0 TRLR\n"
)

NOW = __import__("datetime").date(2020, 1, 1)


def test_both_spouses_private_keeps_family_and_blanks_values() -> None:
    parser = run(BASE, now=NOW)
    # Family record kept (removing it would orphan the child); every free-text
    # value is blanked / swept, structural references remain intact.
    assert "@F1@" in _pointers(parser)
    assert "@I1@" in _pointers(parser)
    assert "@I2@" in _pointers(parser)
    assert "@I3@" in _pointers(parser)
    assert _fam_marr_date(parser, "@F1@") == "private"
    fam = _record(parser, "@F1@")
    by_tag = {child.get_tag(): child for child in fam.get_child_elements()}
    assert by_tag["HUSB"].get_value() == "@I1@"
    assert by_tag["WIFE"].get_value() == "@I2@"
    assert by_tag["CHIL"].get_value() == "@I3@"
    # No dangling references remain anywhere.
    assert not _has_dangling(parser)
    # The child and spouse still carry their FAMC/FAMS pointers to this family.
    out = dump(parser)
    assert "FAMC @F1@" in out
    assert "FAMS @F1@" in out


def test_one_spouse_private_keeps_family_and_scrubs_events() -> None:
    # I1 is private (born 1990); I2 is NOT private (kept name). Add DEAT to I2
    # and give I2 a birth year >100 ago so it stays public.
    text = BASE.replace(
        "1 NAME Jane /Doe/\n1 BIRT\n2 DATE 1992",
        "1 NAME Jane /Doe/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1970",
    )
    parser = run(text, now=NOW)
    assert "@F1@" in _pointers(parser)
    # Event field values became "private".
    assert _fam_marr_date(parser, "@F1@") == "private"
    out = dump(parser)
    assert "private" in out
    # Structure references remain intact.
    assert not _has_dangling(parser)


def test_no_private_member_leaves_family_untouched() -> None:
    # No member — spouse OR child — is private -> the family is left untouched,
    # including its free-text MARR date.  Give every member an age >= 100
    # (old BIRT + a recorded DEAT) so none is classified as private.
    text = (
        BASE.replace("1 BIRT\n2 DATE 1990", "1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1960")
        .replace("1 BIRT\n2 DATE 1992", "1 BIRT\n2 DATE 1898\n1 DEAT\n2 DATE 1960")
        .replace("1 BIRT\n2 DATE 2015", "1 BIRT\n2 DATE 1905\n1 DEAT\n2 DATE 1960")
    )
    parser = run(text, now=NOW)
    assert "@F1@" in _pointers(parser)
    assert _fam_marr_date(parser, "@F1@") == "2013"


def test_child_private_scrubs_family_events() -> None:
    # Regression: when the *only* private member of a family is a child (both
    # spouses kept), the family's free-text event fields must still be blanked.
    # Before the trigger was broadened to CHIL, a child-only-private family
    # leaked its MARR date and PLAC.
    text = (
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1970\n1 FAMS @F1@\n"
        "0 @I2@ INDI\n1 NAME Jane /Doe/\n1 BIRT\n2 DATE 1905\n1 DEAT\n2 DATE 1980\n1 FAMS @F1@\n"
        "0 @I3@ INDI\n1 NAME Kid /Doe/\n1 BIRT\n2 DATE 2015\n1 FAMC @F1@\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I2@\n1 CHIL @I3@\n"
        "1 MARR\n2 DATE 2013\n2 PLAC Boston\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW)
    assert "@F1@" in _pointers(parser)
    # I3 (born 2015, no death) is private; I1/I2 are kept. Family still scrubs.
    assert _fam_marr_date(parser, "@F1@") == "private"
    out = dump(parser)
    assert "Boston" not in out
    # Structure preserved: family + all three individuals, no dangling refs.
    assert "@I1@" in _pointers(parser)
    assert "@I2@" in _pointers(parser)
    assert "@I3@" in _pointers(parser)
    assert not _has_dangling(parser)


def test_empty_event_field_value_preserved() -> None:
    text = (
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1990\n1 FAMS @F1@\n"
        "0 @I2@ INDI\n1 NAME Jane /Doe/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1970\n1 FAMS @F1@\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I2@\n1 MARR\n2 DATE\n0 TRLR\n"
    )
    parser = run(text, now=NOW)
    fam = _record(parser, "@F1@")
    assert fam is not None
    for child in fam.get_child_elements():
        if child.get_tag() == "MARR":
            for sub in child.get_child_elements():
                if sub.get_tag() == "DATE":
                    assert sub.get_value() == ""  # empty preserved


def test_one_spouse_private_drops_family_idno_and_note() -> None:
    # Regression: a kept family must not carry personal data such as a top-level
    # IDNO or a free-text NOTE outside of an event block (the sweep removes both).
    text = (
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1990\n1 FAMS @F1@\n"
        "0 @I2@ INDI\n1 NAME Jane /Doe/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1970\n1 FAMS @F1@\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I2@\n"
        "1 IDNO 7654321\n1 NOTE The wedding was at the park\n1 MARR\n2 DATE 2013\n0 TRLR\n"
    )
    parser = run(text, now=NOW, uuid_suffix=False)
    fam = _record(parser, "@F1@")
    assert fam is not None
    by_tag = {child.get_tag(): child for child in fam.get_child_elements()}
    assert "IDNO" not in by_tag
    assert "NOTE" not in by_tag
    assert "7654321" not in dump(parser)
    assert "the park" not in dump(parser)
    # Event field scrubbing still applies: MARR date of a mixed family is blanked.
    assert _fam_marr_date(parser, "@F1@") == "private"
    # Structural references remain intact.
    assert by_tag["HUSB"].get_value() == "@I1@"
    assert not _has_dangling(parser)


def test_family_without_spouse_or_child_is_kept() -> None:
    # Regression: an "empty" family (no HUSB, no WIFE, no CHIL) must still
    # survive — only free text is blanked, the FAM record is not deleted.
    text = (
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1990\n"
        "0 @F1@ FAM\n"
        "0 @F2@ FAM\n1 CHIL @I1@\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW, uuid_suffix=False)
    ptrs = _pointers(parser)
    assert "@F1@" in ptrs
    assert "@F2@" in ptrs
    assert not _has_dangling(parser)


def test_orphan_single_spouse_private_keeps_family() -> None:
    # Only a HUSB is listed; HUSB is private -> one spouse private -> scrub.
    text = (
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1990\n1 FAMS @F1@\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n1 MARR\n2 DATE 2013\n0 TRLR\n"
    )
    parser = run(text, now=NOW)
    assert "@F1@" in _pointers(parser)
    assert _fam_marr_date(parser, "@F1@") == "private"


def test_inline_name_on_husb_wife_is_stripped() -> None:
    # Regression: real GEDCOM files sometimes carry an inline name after the
    # pointer (``HUSB @I1@ /Jane Smith/``).  Two bugs were present:
    #  1. _spouse_pointers used the full value as the privacy key, so the
    #     family was never scrubbed (MARR date, IDNO all leaked).
    #  2. even if scrubbed, _NO_SCRUB skipped HUSB/WIFE/CHIL entirely,
    #     leaking the inline name.
    text = (
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1990\n1 FAMS @F1@\n"
        "0 @I2@ INDI\n1 NAME Mary /Doe/\n1 BIRT\n2 DATE 1990\n1 FAMS @F1@\n"
        "0 @F1@ FAM\n"
        "1 HUSB @I1@ /Jane Smith/\n"
        "1 WIFE @I2@ /John Doe/\n"
        "1 MARR\n2 DATE 2013\n2 PLAC Boston\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW, uuid_suffix=False)
    fam = _record(parser, "@F1@")
    assert fam is not None
    by_tag = {child.get_tag(): child for child in fam.get_child_elements()}
    # Structural pointers preserved, inline names removed.
    assert by_tag["HUSB"].get_value() == "@I1@"
    assert by_tag["WIFE"].get_value() == "@I2@"
    # Event fields scrubbed (family was private because privacy check now works).
    assert _fam_marr_date(parser, "@F1@") == "private"
    out = dump(parser)
    assert "Jane Smith" not in out
    assert "John Doe" not in out
    assert "Boston" not in out


def test_inline_name_on_husb_does_not_block_privacy() -> None:
    # Even a single spouse with an inline name after the pointer must still
    # trigger family scrubbing when that spouse is private.
    text = (
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1990\n1 FAMS @F1@\n"
        "0 @I2@ INDI\n1 NAME Mary /Doe/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1970\n1 FAMS @F1@\n"
        "0 @F1@ FAM\n"
        "1 HUSB @I1@ /Jane Smith/\n"
        "1 WIFE @I2@\n"
        "1 MARR\n2 DATE 2013\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW, uuid_suffix=False)
    assert _fam_marr_date(parser, "@F1@") == "private"
    fam = _record(parser, "@F1@")
    by_tag = {child.get_tag(): child for child in fam.get_child_elements()}
    assert by_tag["HUSB"].get_value() == "@I1@"
    out = dump(parser)
    assert "Jane Smith" not in out


def test_plac_cont_depth3_is_blank_for_private_family() -> None:
    # MARR > PLAC > CONT (depth 3) must also be cleared; only 2 levels
    # were blanked before the recursive fix.
    text = (
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1990\n1 FAMS @F1@\n"
        "0 @I2@ INDI\n1 NAME Mary /Doe/\n1 BIRT\n2 DATE 1990\n1 FAMS @F1@\n"
        "0 @F1@ FAM\n"
        "1 HUSB @I1@\n1 WIFE @I2@\n"
        "1 MARR\n2 DATE 2013\n2 PLAC Some City State Country\n3 CONT continuation line text\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW, uuid_suffix=False)
    out = dump(parser)
    assert "continuation line text" not in out, "depth-3 CONT value leaked"
    # The PLAC value itself should be replaced
    fam = _record(parser, "@F1@")
    marr = {c.get_tag(): c for c in fam.get_child_elements()}["MARR"]
    plac = {c.get_tag(): c for c in marr.get_child_elements()}["PLAC"]
    assert plac.get_value() == "private"
