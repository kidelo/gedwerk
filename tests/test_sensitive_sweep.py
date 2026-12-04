"""Integration tests for the sensitive-data sweep and pointer suffix."""

from __future__ import annotations

from datetime import date

from conftest import dump, run

NOW = date(2020, 1, 1)


def _indi(parser, ptr: str):
    for child in parser.get_root_element().get_child_elements():
        if child.get_pointer() == ptr:
            return child
    return None


def _sub(element, tag: str):
    """Top-level sub-line of *element* with *tag* (value, or None if absent)."""
    for child in element.get_child_elements():
        if child.get_tag() == tag:
            return child.get_value()
    return None


def _name_sub(element, tag: str):
    """Sub-line of the NAME record of *element* (value, or None if absent)."""
    for child in element.get_child_elements():
        if child.get_tag() != "NAME":
            continue
        for sub in child.get_child_elements():
            if sub.get_tag() == tag:
                return sub.get_value()
        break
    return None


def _has_tag_rec(element, tag: str) -> bool:
    """True when any descendant (below *element*) carries *tag*."""
    for child in element.get_child_elements():
        if child.get_tag() == tag:
            return True
        if _has_tag_rec(child, tag):
            return True
    return False


BASE = (
    "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1990\n"
    "1 NOTE a personal note about John\n"
    "1 OBJE @O1@\n"
    "0 @I2@ INDI\n1 NAME Mary /Doe/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1960\n"
    "1 NOTE a note about a kept person\n"
    "1 OBJE @O2@\n"
    "1 OBJE @O1@\n"
    "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I2@\n1 OBJE @O1@\n1 MARR\n2 DATE 2000\n"
    "0 @O1@ OBJE\n1 FORM image/jpeg\n1 FILE wed-john-mary.jpg\n"
    "0 @O2@ OBJE\n1 FORM image/png\n1 FILE mary-portrait.jpg\n"
    "0 @N1@ NOTE\n1 CONT a standalone note record\n"
    "0 TRLR\n"
)


def test_indi_note_lines_stripped_private_and_kept() -> None:
    parser = run(BASE, now=NOW)
    i1 = _indi(parser, "@I1@")
    i2 = _indi(parser, "@I2@")
    assert i1 is not None and i2 is not None
    # NOTE lines are removed from every INDI (private I1 and kept I2 alike).
    assert not _has_tag_rec(i1, "NOTE")
    assert not _has_tag_rec(i2, "NOTE")


def test_media_refs_stripped_from_indi_and_fam() -> None:
    parser = run(BASE, now=NOW)
    i1 = _indi(parser, "@I1@")
    i2 = _indi(parser, "@I2@")
    root = parser.get_root_element()
    fams = [c for c in root.get_child_elements() if c.get_tag() == "FAM"]
    assert fams
    assert not _has_tag_rec(i1, "OBJE")
    assert not _has_tag_rec(i2, "OBJE")
    for fam in fams:
        assert not _has_tag_rec(fam, "OBJE")


def test_orphan_obje_records_removed() -> None:
    parser = run(BASE, now=NOW)
    root = parser.get_root_element()
    # Media references are stripped from every INDI and FAM.  Both @O1@ (only
    # referenced by private I1 and family F1) and @O2@ (only by kept I2) end up
    # with no surviving reference -> both are removed, so the file paths do not
    # leak and no dangling pointers remain.
    root_pointers = {c.get_pointer() for c in root.get_child_elements() if c.get_pointer()}
    assert "@O1@" not in root_pointers
    assert "@O2@" not in root_pointers
    out = dump(parser)
    assert "wed-john-mary.jpg" not in out
    assert "mary-portrait.jpg" not in out


def test_standalone_note_record_removed() -> None:
    parser = run(BASE, now=NOW)
    root = parser.get_root_element()
    note_records = [c for c in root.get_child_elements() if c.get_tag() == "NOTE"]
    # Top-level NOTE *record* (0 @N1@ NOTE) is deleted by the sweep.
    assert note_records == []
    assert "@N1@" not in [c.get_pointer() for c in root.get_child_elements() if c.get_pointer()]


def test_ptr_suffix_applied_to_private_only() -> None:
    parser = run(BASE, now=NOW)  # uuid_suffix defaults ON
    i1 = _indi(parser, "@I1@")
    i2 = _indi(parser, "@I2@")
    name1 = i1.get_child_elements()[0].get_value()
    name2 = i2.get_child_elements()[0].get_value()
    # The pointer rides on a standard REFN line (not embedded in the NAME).
    assert name1 == "J.D."
    assert _sub(i1, "REFN") == "I1"
    # The BASE fixture's NAME has no GIVN/SURN sub-tags, so neither does output.
    assert _name_sub(i1, "GIVN") is None and _name_sub(i1, "SURN") is None
    # Kept individual: name untouched, no REFN.
    assert name2 == "Mary /Doe/"
    assert _sub(i2, "REFN") is None
    assert _name_sub(i2, "GIVN") is None and _sub(i2, "SURN") is None


def test_ptr_suffix_absent_when_disabled() -> None:
    parser = run(BASE, now=NOW, uuid_suffix=False)
    i1 = _indi(parser, "@I1@")
    name1 = i1.get_child_elements()[0].get_value()
    assert name1 == "J.D."
    assert _sub(i1, "REFN") is None


def test_idempotent_with_suffix() -> None:
    once = dump(run(BASE, now=NOW))
    twice = dump(run(once, now=NOW))
    assert once == twice


# -- Sensitive-tag sweep ----------------------------------------------------


def test_sensitive_tags_dropped_from_kept_individual() -> None:
    # A kept (deceased, old) individual still loses every sensitive tag.
    text = (
        "0 @I1@ INDI\n"
        "1 NAME Old /Person/\n1 SEX M\n"
        "1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1970\n"
        "1 EDUC Engineer\n"
        "1 CAUS Heart failure\n"
        "1 PHON 555-0100\n1 EMAIL old@example.com\n1 WWW http://a.example\n"
        "1 NICK Ollie\n1 RELI Baptist\n1 NATI British\n1 OCCU Tailor\n"
        "1 PROB 1971\n1 BURI\n2 DATE 1 JUL 1970\n1 CHR\n2 PLAC A Church\n"
        "1 CENS\n2 DATE 1920\n1 REFN 999999\n"
        "1 _LDS_BAPM SEALED\n1 _FONE 555-7777\n"
        "0 TRLR\n"
    )
    out = dump(run(text, now=NOW))
    for needle in (
        "Engineer",
        "Heart failure",
        "555-0100",
        "old@example.com",
        "a.example",
        "Ollie",
        "Baptist",
        "British",
        "Tailor",
        "SEALED",
        "555-7777",
        "1971",
        "A Church",
        "999999",
        "EDUC",
        "PHON",
        "REL",
        "_LDS",
        "REFN",
    ):
        assert needle not in out, needle
    # Structural/historical data survives.
    parser = run(text, now=NOW)
    assert _has_tag_rec(_indi(parser, "@I1@"), "BIRT")
    assert _has_tag_rec(_indi(parser, "@I1@"), "DEAT")
    assert _has_tag_rec(_indi(parser, "@I1@"), "SEX")


def test_addr_reduced_to_city() -> None:
    text = (
        "0 @I1@ INDI\n1 NAME Old /Person/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1970\n"
        "1 ADDR\n2 CONT 123 Main St\n2 CITY Boston\n2 STAT MA\n2 CTRY USA\n2 POST 02101\n"
        "0 TRLR\n"
    )
    out = dump(run(text, now=NOW))
    assert "Boston" in out
    assert "123 Main St" not in out
    assert "STAT" not in out
    assert "CTRY" not in out
    assert "02101" not in out


def test_rfem_relationship_dropped_from_kept_individual() -> None:
    # RFEM (relationship to another record) leaks a personal link; it is swept
    # just like every other sensitive tag, even from a kept (deceased) person.
    text = (
        "0 @I1@ INDI\n"
        "1 NAME Old /Person/\n1 SEX M\n"
        "1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1970\n"
        "1 RFEM A cousin or close relative\n"
        "0 TRLR\n"
    )
    out = dump(run(text, now=NOW))
    assert "RFEM" not in out
    assert "cousin" not in out
    assert _has_tag_rec(_indi(run(text, now=NOW), "@I1@"), "BIRT")


def test_addr_without_city_dropped_wholesale() -> None:
    for addr in ("1 ADDR\n2 CONT 123 Main St\n2 STAT MA\n", "1 ADDR 42 Short St\n"):
        text = (
            "0 @I1@ INDI\n1 NAME Old /Person/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1970\n"
            f"{addr}\n0 TRLR\n"
        )
        out = dump(run(text, now=NOW))
        assert "Main St" not in out and "Short St" not in out


def test_addr_on_family_event_reduced_to_city() -> None:
    text = (
        "0 @I1@ INDI\n1 NAME Old /A/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1970\n1 FAMS @F1@\n"
        "0 @I2@ INDI\n1 NAME Old /B/\n1 BIRT\n2 DATE 1905\n1 DEAT\n2 DATE 1980\n1 FAMS @F1@\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I2@\n"
        "1 MARR\n2 DATE 1930\n2 ADDR\n3 CONT 5 High St\n3 CITY Salem\n3 STAT MA\n"
        "2 SOUR A source\n"
        "0 TRLR\n"
    )
    out = dump(run(text, now=NOW))
    assert "Salem" in out
    assert "5 High St" not in out
    assert "A source" not in out


def test_subm_record_removed() -> None:
    # A top-level SUBM record carries the submitter's name, e-mail and other
    # personal data (the tree is usually created by a living person).  Like
    # NOTE and SOUR it is removed entirely, so the submitter never survives.
    text = (
        "0 @I1@ INDI\n1 NAME Old /Person/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1970\n"
        "0 @U1@ SUBM\n1 NAME A /Submitter/\n1 EMAIL submitter@example.com\n"
        "1 ADDR\n2 STRE street\n2 CITY Town\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW)
    root = parser.get_root_element()
    pointers = {c.get_pointer() for c in root.get_child_elements() if c.get_pointer()}
    assert "@U1@" not in pointers
    out = dump(parser)
    assert "Submitter" not in out
    assert "submitter@example.com" not in out
    assert "street" not in out


def test_head_sanitized_to_neutral_metadata() -> None:
    # The HEAD record identifies the author and the project: the program
    # citation (with CORP), the free-text NOTE (and its CONT/CONC lines), the
    # copyright holder, the source file name, the SUBM reference and custom
    # lines must all go.  Only neutral format metadata survives.
    text = (
        "0 HEAD\n"
        "1 CHAR UTF-8\n"
        "1 SOUR PGM\n2 VERS 1.0\n2 NAME Sample Program\n2 CORP Jane Sample\n"
        "1 DATE 1 JAN 2020\n2 TIME 00:00:00\n"
        "1 GEDC\n2 VERS 5.5.1\n2 FORM LINEAGE-LINKED\n"
        "1 SUBM @U1@\n"
        "1 FILE source.ged\n"
        "1 NOTE Author project foreword\n2 CONT private details\n2 CONC more text\n"
        "1 COPR Jane Sample\n"
        "1 _NAVM 2\n2 _NAVI @I504@\n"
        "0 @U1@ SUBM\n1 NAME A /Submitter/\n"
        "0 @I1@ INDI\n1 NAME Old /Person/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1970\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW)
    head = [c for c in parser.get_root_element().get_child_elements() if c.get_tag() == "HEAD"][0]
    tags = [c.get_tag() for c in head.get_child_elements()]
    assert set(tags) == {"CHAR", "DATE", "GEDC"}, tags
    out = dump(parser)
    assert "UTF-8" in out
    assert "1 JAN 2020" in out
    assert "00:00:00" in out  # TIME child of the kept DATE block
    assert "5.5.1" in out  # GEDC/VERS of the kept GEDC block
    assert "Sample Program" not in out
    assert "Jane Sample" not in out
    assert "source.ged" not in out
    assert "Author project foreword" not in out
    assert "private details" not in out
    assert "more text" not in out
    assert "_NAVM" not in out
    assert "_NAVI" not in out
    assert "@U1@" not in out


def test_head_sweep_idempotent() -> None:
    text = (
        "0 HEAD\n1 CHAR UTF-8\n1 SOUR P\n2 NAME Pname\n2 CORP Corp\n"
        "1 NOTE a\n2 CONT b\n1 COPR C\n1 FILE f.ged\n1 SUBM @U1@\n1 _X 1\n"
        "0 @U1@ SUBM\n1 NAME S\n"
        "0 @I1@ INDI\n1 NAME Old /Person/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1970\n"
        "0 TRLR\n"
    )
    once = dump(run(text, now=NOW))
    twice = dump(run(once, now=NOW))
    assert once == twice


def test_sour_records_removed_without_dangling_refs() -> None:
    text = (
        "0 @I1@ INDI\n1 NAME Old /Person/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1970\n1 SOUR @S1@\n"
        "2 PAGE 12\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n1 MARR\n2 DATE 1930\n2 SOUR @S1@\n"
        "0 @S1@ SOUR\n1 TITL A private census\n1 DATA\n2 TEXT Home address listed\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW)
    root = parser.get_root_element()
    pointers = {c.get_pointer() for c in root.get_child_elements() if c.get_pointer()}
    assert "@S1@" not in pointers
    out = dump(parser)
    assert "A private census" not in out
    assert "Home address listed" not in out
    # No dangling SOUR references survive.
    for rec in root.get_child_elements():
        assert not any(c.get_tag() == "SOUR" for c in _walk(rec)), "dangling SOUR reference"


def test_obje_referenced_only_by_note_record_removed() -> None:
    # The top-level NOTE record is deleted; its OBJE reference disappears with
    # it, so the OBJE record is left unreferenced and removed too.
    text = (
        "0 @I1@ INDI\n1 NAME Old /Person/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1970\n"
        "0 @N1@ NOTE\n1 CONT See photo\n1 OBJE @O1@\n"
        "0 @O1@ OBJE\n1 FORM image/png\n1 FILE secret.jpg\n"
        "0 TRLR\n"
    )
    out = dump(run(text, now=NOW))
    assert "secret.jpg" not in out
    assert "@O1@" not in out
    assert "@N1@" not in out


def test_sweep_idempotent() -> None:
    text = (
        "0 @I1@ INDI\n1 NAME Old /Person/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1970\n"
        "1 ADDR\n2 CONT 1 High St\n2 CITY Boston\n2 STAT MA\n"
        "1 OCCU Baker\n1 NOTE hi\n1 SOUR @S1@\n"
        "0 @S1@ SOUR\n1 TITL T\n"
        "0 @N1@ NOTE\n1 CONT n\n"
        "0 TRLR\n"
    )
    once = dump(run(text, now=NOW))
    twice = dump(run(once, now=NOW))
    assert once == twice


def _walk(element):
    for child in element.get_child_elements():
        yield child
        yield from _walk(child)


def test_repo_and_custom_toplevel_removed() -> None:
    """REPO records and _-prefixed top-level records must be removed by the sweep."""
    text = (
        "0 HEAD\n"
        "1 GEDC\n"
        "2 VERS 5.5.1\n"
        "0 @I1@ INDI\n"
        "1 NAME John /Doe/\n"
        "1 SEX M\n"
        "1 BIRT\n"
        "2 DATE 1920\n"
        "1 DEAT\n"
        "2 DATE 1990\n"
        "0 @R1@ REPO\n"
        "1 NAME Some Genealogy Archive\n"
        "1 PHON 12345\n"
        "0 @L1@ _LOC\n"
        "1 NAME Brandenburg\n"
        "1 _GOV XX\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW)
    top_tags = {el.get_tag() for el in parser.get_root_element().get_child_elements()}
    assert "REPO" not in top_tags, f"REPO not removed: {top_tags}"
    assert "_LOC" not in top_tags, f"_LOC not removed: {top_tags}"
    assert "INDI" in top_tags
    assert "HEAD" in top_tags
