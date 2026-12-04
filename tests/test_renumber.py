"""Tests for the ``--renumber-ids`` option (Task B)."""

from __future__ import annotations

import csv
from datetime import date

from conftest import dump, run

NOW = date(2020, 1, 1)

BASE = (
    "0 @I7@ INDI\n1 NAME Adam /Eve/\n1 BIRT\n2 DATE 1990\n1 FAMS @F3@\n"
    "0 @I12@ INDI\n1 NAME Ada /Eve/\n1 BIRT\n2 DATE 1992\n1 FAMS @F3@\n"
    "0 @I44@ INDI\n1 NAME Child /Eve/\n1 BIRT\n2 DATE 2010\n1 FAMC @F3@\n"
    "0 @F3@ FAM\n1 HUSB @I7@\n1 WIFE @I12@\n1 CHIL @I44@\n1 MARR\n2 DATE 2012\n"
    "0 TRLR\n"
)


def _pointers(parser) -> list[str]:
    return [c.get_pointer() for c in parser.get_root_element().get_child_elements()]


def _has_dangling(parser) -> bool:
    pointers = set(_pointers(parser))
    ref_tags = {"FAMS", "FAMC", "HUSB", "WIFE", "CHIL"}
    for rec in parser.get_root_element().get_child_elements():
        for child in rec.get_child_elements():
            if child.get_tag() in ref_tags and child.get_value() not in pointers:
                return True
    return False


def test_renumber_gives_contiguous_ids() -> None:
    parser = run(BASE, now=NOW, renumber_ids=True, uuid_suffix=False)
    ptrs = _pointers(parser)
    ind = [p for p in ptrs if p and p.startswith("@I")]
    fam = [p for p in ptrs if p and p.startswith("@F")]
    assert ind == ["@I1@", "@I2@", "@I3@"], ind
    assert fam == ["@F1@"], fam


def test_renumber_keeps_every_record() -> None:
    # No INDI/FAM may disappear: the option only renumbers.
    parser = run(BASE, now=NOW, renumber_ids=True, uuid_suffix=False)
    ptrs = _pointers(parser)
    assert len([p for p in ptrs if p.startswith("@I")]) == 3
    assert len([p for p in ptrs if p.startswith("@F")]) == 1


def test_renumber_rewrites_all_references() -> None:
    parser = run(BASE, now=NOW, renumber_ids=True, uuid_suffix=False)
    assert not _has_dangling(parser)
    import re

    out = dump(parser)
    for m in re.findall(r"@([IF]\d+)@", out):
        assert f"@{m}@" in _pointers(parser)


def test_renumber_idempotent() -> None:
    once = run(BASE, now=NOW, renumber_ids=True, uuid_suffix=False)
    again = run(dump(once), now=NOW, renumber_ids=True, uuid_suffix=False)
    assert dump(once) == dump(again)


def test_renumber_off_by_default() -> None:
    # Without the flag, the original (gapped) ids are preserved.
    parser = run(BASE, now=NOW, uuid_suffix=False)
    ptrs = _pointers(parser)
    assert "@I7@" in ptrs
    assert "@I12@" in ptrs
    assert "@I44@" in ptrs
    assert "@F3@" in ptrs


def test_renumber_name_suffix_uses_new_pointer() -> None:
    # The pointer lives on a standard REFN line (not in the NAME).  The suffix
    # runs after renumber, so the REFN must carry the *new* pointer, and the
    # NAME must be clean (no embedded pointer).
    parser = run(BASE, now=NOW, renumber_ids=True, uuid_suffix=True)
    out = dump(parser)
    assert "1 REFN I1" in out
    assert "1 REFN I2" in out
    assert "1 REFN I3" in out
    # Clean NAMEs (no in-name pointers from a previous run).
    assert "1 NAME A.E." in out
    assert "[@I" not in out
    assert "I7" not in out and "I12" not in out and "I44" not in out


def test_renumber_does_not_touch_obje_or_head() -> None:
    # OBJE and HEAD are OUTSIDE the lineage renumbering scope; INDI/FAM get
    # fresh ids.  A top-level SUBM record and the HEAD's SUBM reference are
    # both deleted by the sensitive-data sweep (submitter identity is personal
    # data), independent of renumbering.
    text = (
        "0 HEAD\n1 SUBM @U1@\n0 @U1@ SUBM\n1 NAME Me\n"
        "0 @I1@ INDI\n1 NAME A /B/\n1 BIRT\n2 DATE 1990\n"
        "0 @I20@ INDI\n1 NAME C /D/\n1 BIRT\n2 DATE 1992\n1 FAMS @F5@\n"
        "0 @F5@ FAM\n1 HUSB @I20@\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW, renumber_ids=True, uuid_suffix=False)
    ptrs = set(_pointers(parser))
    # INDI renumbered; Fam renumbered.
    ind = [p for p in ptrs if p.startswith("@I")]
    assert sorted(ind) == ["@I1@", "@I2@"], ind
    fam = [p for p in ptrs if p.startswith("@F")]
    assert fam == ["@F1@"], fam
    # SUBM record was swept away (submitter identity must not survive).
    assert "@U1@" not in ptrs


def test_renumber_preserves_privacy_decision() -> None:
    # A private person stays private after renumbering; their name is the
    # initials (not the pointer), and the pointer (when on) is the new id in REFN.
    parser = run(BASE, now=NOW, renumber_ids=True, uuid_suffix=True)
    out = dump(parser)
    # All three individuals are living -> private; no real names survive.
    assert "Adam" not in out and "Ada" not in out and "Child" not in out
    # Clean NAMES; new pointers live in REFN.
    assert "1 NAME A.E." in out and "1 NAME C.E." in out
    assert "1 REFN I1" in out and "1 REFN I2" in out and "1 REFN I3" in out
    assert "1 REFN I7" not in out and "1 REFN I12" not in out and "1 REFN I44" not in out


def test_renumber_inline_name_pointer_rewritten_not_dangling() -> None:
    """Regression (HIGH): a reference line with a trailing inline name
    (``HUSB @I8@ /John inline/``) must be rewritten to the new pointer and the
    inline name preserved — the old exact-match rewrite produced a dangling
    reference (``@I8@``) because the inline name broke the map lookup.

    Both persons are KEPT (each has a recorded DEAT → definite_dead), so the
    family scrub does not normalise the HUSB/WIFE lines — they reach the
    renumber transformer with the inline name intact.
    """
    text = (
        "0 @I7@ INDI\n1 NAME Jane /OldA/\n1 SEX F\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1990\n"
        "0 @I8@ INDI\n1 NAME John /OldB/\n1 SEX M\n1 BIRT\n2 DATE 1895\n1 DEAT\n2 DATE 1985\n"
        "0 @F9@ FAM\n1 HUSB @I8@ /John OldB inline/\n1 WIFE @I7@ /Jane OldA inline/\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW, renumber_ids=True, uuid_suffix=False)
    ptrs = set(_pointers(parser))
    # All INDI/FAM references must point to an existing top-level record.
    for rec in parser.get_root_element().get_child_elements():
        for child in rec.get_child_elements():
            if child.get_tag() in {"HUSB", "WIFE", "CHIL", "FAMS", "FAMC"}:
                first = (child.get_value() or "").split()[0]
                assert first in ptrs, f"{child.get_tag()} -> {first!r} not in {ptrs}"
    # The inline name must be preserved (not silently dropped).
    fam = [c for c in parser.get_root_element().get_child_elements() if c.get_tag() == "FAM"][0]
    for child in fam.get_child_elements():
        if child.get_tag() in {"HUSB", "WIFE"}:
            val = child.get_value()
            assert "inline" in val, f"{child.get_tag()} lost inline name: {val!r}"


def test_renumber_csv_pointer_column_tracks_new_id(tmp_path) -> None:
    # The audit CSV's ``pointer`` column must match the ids in the output
    # (the new ones, not the original input ids).
    out = tmp_path / "report.csv"
    parser = run(BASE, now=NOW, uuid_suffix=False, renumber_ids=True, report_path=out)
    with out.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    ind_ids = [p for p in _pointers(parser) if p.startswith("@I")]
    assert sorted(r["pointer"] for r in rows) == sorted(ind_ids)
