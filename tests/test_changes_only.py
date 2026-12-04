"""Tests for the ``--annotate --changes-only`` (delta) mode.

The flag is annotate-mode-only.  After the three additive disclose transformers
run, a fourth :class:`ChangesOnlyTransformer` prunes the tree to:

* the top-level ``HEAD`` record (kept, including the provenance NOTE);
* the top-level ``INDI`` records that actually received an ``EST BET`` band
  or a bare ``DEAT`` marker (detected from the tree's current state);
* the top-level ``FAM`` records where at least one of ``HUSB``/``WIFE``/``CHIL``
  is in that kept INDI set;
* the trailing ``TRLR`` (always kept).

Everything else — unchanged INDI, orphan FAM, top-level ``OBJE`` / ``SOUR`` /
``NOTE`` / ``SUBM`` records — is dropped, along with the dangling
``1 OBJE @..@`` / ``1 SOUR @..@`` sub-lines on the kept INDI / FAM records so
no dangling references survive.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from conftest import dump, parse, run

from gedwerk.anonymize.pipeline import Anonymizer

NOW = date(2025, 1, 1)


# ---------------------------------------------------------------------------
# Pipeline wiring: changes_only requires annotate mode.
# ---------------------------------------------------------------------------
def test_changes_only_requires_annotate() -> None:
    with pytest.raises(ValueError):
        Anonymizer(now=NOW, mode="privacy", changes_only=True)


def test_changes_only_defaults_false() -> None:
    assert Anonymizer(now=NOW).changes_only is False


def test_changes_only_appends_transformer() -> None:
    ann = [type(t).__name__ for t in Anonymizer(now=NOW, mode="annotate")._default_transformers({})]
    assert "ChangesOnlyTransformer" not in ann

    ann_cos = [
        type(t).__name__
        for t in Anonymizer(now=NOW, mode="annotate", changes_only=True)._default_transformers({})
    ]
    assert "ChangesOnlyTransformer" in ann_cos


# ---------------------------------------------------------------------------
# Core behaviour: only the changed INDI survive; the unchanged INDI go away.
# ---------------------------------------------------------------------------
def _mixed_tree() -> str:
    """I1 (recorded BIRT 1910, kept), I2 (no BIRT, gets EST band), I3 (no BIRT,
    no anchors, not estimated).  I1 + I2 are FAM F1's spouses; I3 is lone (in F2)."""
    return (
        "0 HEAD\n"
        "1 CHAR UTF-8\n"
        "0 @I1@ INDI\n"
        "1 NAME A /X/\n"
        "1 SEX F\n"
        "1 BIRT\n"
        "2 DATE 1910\n"
        "1 DEAT\n"
        "2 DATE 1970\n"
        "1 FAMS @F1@\n"
        "0 @I2@ INDI\n"
        "1 NAME B /X/\n"
        "1 SEX M\n"
        "1 FAMS @F1@\n"
        "0 @I3@ INDI\n"
        "1 NAME C /Y/\n"
        "1 SEX M\n"
        "1 FAMS @F2@\n"
        "0 @F1@ FAM\n"
        "1 HUSB @I2@\n"
        "1 WIFE @I1@\n"
        "0 @F2@ FAM\n"
        "1 HUSB @I3@\n"
        "0 @O1@ OBJE\n"
        "1 FILE photo.jpg\n"
        "0 @S1@ SOUR\n"
        "1 TITL Some source\n"
        "0 TRLR\n"
    )


def test_changes_only_keeps_estimated_indi_only() -> None:
    text = _mixed_tree()
    out = dump(run(text, now=NOW, mode="annotate", changes_only=True))
    # I2 received the EST band (derived from I1's anchor) -> kept.
    assert "@I2@ INDI" in out
    assert "EST BET" in out
    # I1 had a recorded BIRT (no EST band, no bare DEAT) -> not changed -> dropped.
    assert "@I1@ INDI" not in out
    # I3 has no anchors at all -> also dropped.
    assert "@I3@ INDI" not in out


def test_changes_only_keeps_fam_with_changed_member() -> None:
    text = _mixed_tree()
    out = dump(run(text, now=NOW, mode="annotate", changes_only=True))
    # F1 contains I2 (changed) -> kept.  F2 contains only I3 (unchanged) -> dropped.
    assert "@F1@ FAM" in out
    assert "@F2@ FAM" not in out


def test_changes_only_drops_obje_sour_records() -> None:
    text = _mixed_tree()
    out = dump(run(text, now=NOW, mode="annotate", changes_only=True))
    assert "@O1@ OBJE" not in out
    assert "@S1@ SOUR" not in out


def test_changes_only_strips_dangling_sub_refs() -> None:
    # Add 1 OBJE @O1@ and 1 SOUR @S1@ under a changed INDI; both must be gone.
    text = (
        "0 HEAD\n"
        "1 CHAR UTF-8\n"
        "0 @I1@ INDI\n"
        "1 NAME A /X/\n"
        "1 SEX F\n"
        "1 BIRT\n"
        "2 DATE 1910\n"
        "1 DEAT\n"
        "2 DATE 1970\n"
        "1 FAMS @F1@\n"
        "0 @I2@ INDI\n"
        "1 NAME B /X/\n"
        "1 SEX M\n"
        "1 FAMS @F1@\n"
        "1 OBJE @O1@\n"
        "1 SOUR @S1@\n"
        "0 @F1@ FAM\n"
        "1 HUSB @I2@\n"
        "1 WIFE @I1@\n"
        "1 OBJE @O1@\n"
        "1 SOUR @S1@\n"
        "0 @O1@ OBJE\n"
        "1 FILE photo.jpg\n"
        "0 @S1@ SOUR\n"
        "1 TITL Shared\n"
        "0 TRLR\n"
    )
    out = dump(run(text, now=NOW, mode="annotate", changes_only=True))
    # I2 (changed) survives but its OBJE/SOUR sub-lines are gone.
    assert "@I2@ INDI" in out
    i2 = out.split("@I2@ INDI", 1)[1].split("\n0 @", 1)[0]
    assert "OBJE @O1@" not in i2
    assert "SOUR @S1@" not in i2
    # And neither is the FAM's (it's a kept FAM).
    f1 = out.split("@F1@ FAM", 1)[1].split("\n0 @", 1)[0]
    assert "OBJE @O1@" not in f1
    assert "SOUR @S1@" not in f1
    # The top-level OBJE / SOUR records themselves are also dropped.
    assert "@O1@ OBJE" not in out
    assert "@S1@ SOUR" not in out


def test_changes_only_keeps_head_with_provenance() -> None:
    out = dump(run(_mixed_tree(), now=NOW, mode="annotate", changes_only=True))
    assert "0 HEAD" in out
    assert "EST-Band" in out
    assert "TRLR" in out


def test_changes_only_kept_fam_has_no_dangling_member_refs() -> None:
    # I1 is dropped (no marker), but F1 is kept for I2 — the WIFE reference to
    # the dropped I1 must be stripped so the delta carries no dangling refs.
    out = dump(run(_mixed_tree(), now=NOW, mode="annotate", changes_only=True))
    assert "@F1@ FAM" in out
    f1 = out.split("@F1@ FAM", 1)[1].split("\n0 @", 1)[0]
    assert "WIFE @I1@" not in f1
    assert "HUSB @I2@" in f1
    # The kept INDI's FAMS reference to the kept FAM survives.
    i2 = out.split("@I2@ INDI", 1)[1].split("\n0 @", 1)[0]
    assert "FAMS @F1@" in i2
    from gedwerk.analyze.validate import validate

    report = validate(parse(out).get_root_element())
    assert not any(i.code == "E_DANG_REF" for i in report.errors)


def test_changes_only_death_marker_fam_no_dangling_husb() -> None:
    # _death_marker_tree: I1 (P, dead 1910) is dropped, I2 (C) is kept for its
    # bare DEAT marker — F1's HUSB ref to the dropped I1 must be stripped.
    out = dump(run(_death_marker_tree(), now=NOW, mode="annotate", changes_only=True))
    f1 = out.split("@F1@ FAM", 1)[1].split("\n0 @", 1)[0]
    assert "HUSB @I1@" not in f1
    assert "CHIL @I2@" in f1


# ---------------------------------------------------------------------------
# Death-marker side: a bare-DEAT person is also a "changed" INDI.
# ---------------------------------------------------------------------------
def _death_marker_tree() -> str:
    return (
        "0 HEAD\n"
        "1 CHAR UTF-8\n"
        "0 @I1@ INDI\n"
        "1 NAME P /A/\n"
        "1 SEX M\n"
        "1 BIRT\n"
        "2 DATE 1880\n"
        "1 DEAT\n"
        "2 DATE 1910\n"
        "1 FAMS @F1@\n"
        "0 @I2@ INDI\n"
        "1 NAME C /A/\n"
        "1 SEX M\n"
        "1 BIRT\n"
        "2 DATE 1000\n"
        "1 FAMC @F1@\n"
        "0 @F1@ FAM\n"
        "1 HUSB @I1@\n"
        "1 CHIL @I2@\n"
        "0 TRLR\n"
    )


def test_changes_only_keeps_death_marker_indi() -> None:
    # NOW=2025 -> cutoff=1925.  P died 1910 -> C is inferred definite-dead.
    # C's own BIRT of 1000 is a placeholder (no estimator change), but C
    # gets a bare DEAT marker, which puts it in the kept set.
    out = dump(run(_death_marker_tree(), now=NOW, mode="annotate", changes_only=True))
    assert "@I2@ INDI" in out
    i2 = out.split("@I2@ INDI", 1)[1].split("\n0 @", 1)[0]
    assert "DEAT" in i2


def test_changes_only_drops_unchanged_member() -> None:
    # I1 (the parent) has a BIRT 1880 (not an EST band) and a dated DEAT (not a
    # bare marker) -> carries no change -> dropped, even though F1 is kept for I2.
    out = dump(run(_death_marker_tree(), now=NOW, mode="annotate", changes_only=True))
    assert "@I1@ INDI" not in out


# ---------------------------------------------------------------------------
# Idempotency: running annotate --changes-only twice is byte-identical.
# ---------------------------------------------------------------------------
def test_changes_only_idempotent() -> None:
    first = dump(run(_mixed_tree(), now=NOW, mode="annotate", changes_only=True))
    second = dump(run(first, now=NOW, mode="annotate", changes_only=True))
    assert first == second


# ---------------------------------------------------------------------------
# Report: even in changes-only, the CSV still records every input person.
# ---------------------------------------------------------------------------
def test_changes_only_report_covers_all_input_indi(tmp_path: Path) -> None:
    text = _mixed_tree()
    report = tmp_path / "report.csv"
    root = parse(text).get_root_element()
    Anonymizer(now=NOW, mode="annotate", changes_only=True, report_path=report).anonymize(root)
    rows = [ln for ln in report.read_text(encoding="utf-8").splitlines() if ln]
    header, *body = rows
    assert len(body) == 3  # I1, I2, I3 all captured at snapshot time
    private_idx = header.split(",").index("private")
    for ln in body:
        assert ln.split(",")[private_idx] == "no"


# ---------------------------------------------------------------------------
# CLI: --changes-only implies --annotate; without it, --annotate is still
# required (otherwise Anonymizer.__post_init__ would raise, caught as rc=1
# is NOT the path — we just verify the wiring: with --changes-only we get
# annotate output + the prune).
# ---------------------------------------------------------------------------
def test_cli_changes_only_flag(tmp_path: Path) -> None:
    from gedwerk.anonymize.cli import main

    src = tmp_path / "in.ged"
    out = tmp_path / "out.ged"
    src.write_text(_mixed_tree(), encoding="utf-8")
    rc = main([str(src), str(out), "--changes-only"])
    assert rc == 0
    body = out.read_text(encoding="utf-8")
    assert "@I2@ INDI" in body
    assert "@I1@ INDI" not in body
    assert "@O1@ OBJE" not in body
    assert "EST BET" in body
