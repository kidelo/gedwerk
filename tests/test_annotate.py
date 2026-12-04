"""Tests for the ``--annotate`` (1:1 passthrough) mode.

``mode="annotate"`` runs an *additive* pipeline: the sensitive-data sweep,
individual-record stripping, family scrubbing, orphan cleanup, ID renumbering
and pointer-suffix steps are all skipped, so living people's data is preserved
in the output.  Only three disclosure markers are added:

* birth-year estimates written as ``EST BET <lo> AND <hi>`` (confidence band);
* a bare ``DEAT`` line (no ``DATE``) on definite-dead individuals who have no
  own ``DEAT``/``BURI`` record;
* a German provenance NOTE in the ``HEAD`` record.

The estimator is always active in annotate mode (independent of the
``estimate_birth`` flag), and the estimator must never overwrite a recorded
birth year or replace an earlier estimate.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
from conftest import dump, parse, run

from gedwerk.anonymize.pipeline import Anonymizer

NOW = date(2025, 1, 1)


# ---------------------------------------------------------------------------
# 1:1 passthrough — names, dates, addresses, family events, OBJE, SOUR, NOTE all
# stay in the output; only additive markers are added.
# ---------------------------------------------------------------------------
def test_passthrough_preserves_everything() -> None:
    text = (
        "0 HEAD\n"
        "1 SOUR Gedcom\n"
        "2 NAME Gedcom\n"
        "2 VERS 9.0\n"
        "1 DATE 10 MAY 2020\n"
        "1 GEDC\n"
        "2 VERS 5.5\n"
        "2 FORM LINEAGE-LINKED\n"
        "1 CHAR UTF-8\n"
        "0 @I1@ INDI\n"
        "1 NAME John /Smith/\n"
        "1 SEX M\n"
        "1 BIRT\n"
        "2 DATE 12 JAN 1927\n"
        "2 PLAC Chicago, IL, USA\n"
        "1 DEAT\n"
        "2 DATE 15 MAR 1985\n"
        "2 PLAC Boston, MA, USA\n"
        "1 FAMS @F1@\n"
        "1 NOTE Grandfather. Served in the war.\n"
        "0 @I2@ INDI\n"
        "1 NAME Mary /Smith/\n"
        "1 SEX F\n"
        "1 BIRT\n"
        "2 DATE 3 JUL 1930\n"
        "2 PLAC Boston, MA, USA\n"
        "1 DEAT\n"
        "2 DATE 1 NOV 1990\n"
        "1 FAMS @F1@\n"
        "1 ADDR\n"
        "2 CITY Springfield\n"
        "2 STAE Massachusetts\n"
        "1 OBJE\n"
        "2 FILE wedding.jpg\n"
        "0 @F1@ FAM\n"
        "1 HUSB @I1@\n"
        "1 WIFE @I2@\n"
        "1 MARR\n"
        "2 DATE 15 APR 1949\n"
        "2 PLAC Boston, MA, USA\n"
        "0 @O1@ OBJE\n"
        "1 FILE photo.jpg\n"
        "0 @S1@ SOUR\n"
        "1 TITL Census 1950\n"
        "0 @N1@ NOTE\n"
        "1 CONT Shared note.\n"
        "0 TRLR\n"
    )
    out = dump(run(text, now=NOW, mode="annotate"))
    # No stripping of sensitive data
    assert "1 SOUR Gedcom" in out
    assert "1 ADDR" in out
    assert "2 STAE Massachusetts" in out
    assert "1 NOTE Grandfather. Served in the war." in out
    assert "2 CITY Springfield" in out
    assert "0 @O1@ OBJE" in out
    assert "0 @S1@ SOUR" in out
    assert "0 @N1@ NOTE" in out
    assert "2 FILE wedding.jpg" in out
    # Names / dates / addresses retained verbatim
    assert "John /Smith/" in out
    assert "12 JAN 1927" in out
    assert "Chicago, IL, USA" in out
    # MARR event retained (no family scrubbing)
    assert "15 APR 1949" in out
    # No pointer suffix on any name (annotate never adds a suffix)
    assert "[@I1@]" not in out
    assert "[@I2@]" not in out
    # I1 already had a dated DEAT; the death-marker step must not add a second DEAT.
    i1 = out.split("@I1@ INDI", 1)[1].split("\n0 @", 1)[0]
    assert len(re.findall(r"^1 DEAT$", i1, flags=re.M)) == 1


# ---------------------------------------------------------------------------
# EST range — the estimator writes an ``EST BET <lo> AND <hi>`` band, never
# ``ABT <decade>``.  A recorded BIRT year is never touched.
# ---------------------------------------------------------------------------
def _est_anchor_tree() -> str:
    """A three-person pedigree with one missing birth year (the child)."""
    return (
        "0 HEAD\n"
        "1 CHAR UTF-8\n"
        "0 @I1@ INDI\n"
        "1 NAME Mother /Anch/\n"
        "1 SEX F\n"
        "1 BIRT\n"
        "2 DATE 1910\n"
        "1 DEAT\n"
        "2 DATE 1970\n"
        "1 FAMS @F1@\n"
        "0 @I2@ INDI\n"
        "1 NAME Father /Anch/\n"
        "1 SEX M\n"
        "1 BIRT\n"
        "2 DATE 1915\n"
        "1 DEAT\n"
        "2 DATE 1985\n"
        "1 FAMS @F1@\n"
        "0 @I3@ INDI\n"
        "1 NAME Child /Anch/\n"
        "1 SEX M\n"
        "1 FAMC @F1@\n"
        "0 @F1@ FAM\n"
        "1 HUSB @I2@\n"
        "1 WIFE @I1@\n"
        "1 CHIL @I3@\n"
        "0 TRLR\n"
    )


def _section(out: str, pointer: str) -> str:
    tail = out.split(pointer + " INDI", 1)[1]
    return tail.split("\n0 @", 1)[0]


def test_annotate_est_range_band_not_abt() -> None:
    out = dump(run(_est_anchor_tree(), now=NOW, mode="annotate"))
    i3 = _section(out, "@I3@")
    assert "BIRT" in i3
    # The child has no recorded BIRT, so the estimator must add an EST BET band.
    assert "EST BET" in i3
    # No ABT anywhere (privacy style is off; annotate writes the band).
    assert "ABT" not in out


def test_annotate_does_not_overwrite_recorded_birth() -> None:
    out = dump(run(_est_anchor_tree(), now=NOW, mode="annotate"))
    # Recorded BIRT values survive verbatim (never replaced with an EST band).
    i1 = _section(out, "@I1@")
    i2 = _section(out, "@I2@")
    assert "1910" in i1
    assert "EST BET" not in i1
    assert "1915" in i2
    assert "EST BET" not in i2


# ---------------------------------------------------------------------------
# Death marker — a definite-dead (parent died > 100 years before NOW) individual
# without a own DEAT/BURI gets a bare ``DEAT`` line; those who already have a
# dated DEAT/BURI are left alone; living people get no marker.
# ---------------------------------------------------------------------------
def _parent_child_tree(parent_death: str) -> str:
    return (
        "0 HEAD\n"
        "1 CHAR UTF-8\n"
        "0 @I1@ INDI\n"
        "1 NAME Parent /Anch/\n"
        "1 SEX M\n"
        "1 BIRT\n"
        "2 DATE 1880\n"
        "1 DEAT\n"
        f"2 DATE {parent_death}\n"
        "1 FAMS @F1@\n"
        "0 @I2@ INDI\n"
        "1 NAME Child /Anch/\n"
        "1 SEX M\n"
        "1 FAMC @F1@\n"
        "0 @F1@ FAM\n"
        "1 HUSB @I1@\n"
        "1 CHIL @I2@\n"
        "0 TRLR\n"
    )


def test_death_marker_on_inferred_dead_child() -> None:
    # NOW=2025 -> cutoff = 2025-100 = 1925.  Parent died 1910 (< 1925) -> the
    # child is inferred definite-dead, has no own DEAT/BURI, so get a bare DEAT.
    parser = run(_parent_child_tree("1910"), now=NOW, mode="annotate")
    root = parser.get_root_element()
    i2 = [el for el in root.get_child_elements() if el.get_pointer() == "@I2@"][0]
    # The child must now have a DEAT element with no DATE child (a bare marker).
    deats = [c for c in i2.get_child_elements() if c.get_tag() == "DEAT"]
    assert len(deats) == 1
    assert [g for g in deats[0].get_child_elements() if g.get_tag() == "DATE"] == []


def test_death_marker_skips_when_parent_death_recent() -> None:
    # Parent died 2000; cutoff = 1925; 2000 > 1925 -> child NOT inferred dead.
    parser = run(_parent_child_tree("2000"), now=NOW, mode="annotate")
    root = parser.get_root_element()
    i2 = [el for el in root.get_child_elements() if el.get_pointer() == "@I2@"][0]
    assert [c for c in i2.get_child_elements() if c.get_tag() == "DEAT"] == []


def test_death_marker_does_not_duplicate_existing_deat() -> None:
    # I1 already has a dated DEAT -> the death-marker step must keep only that one.
    parser = run(_parent_child_tree("1910"), now=NOW, mode="annotate")
    root = parser.get_root_element()
    i1 = [el for el in root.get_child_elements() if el.get_pointer() == "@I1@"][0]
    deats = [c for c in i1.get_child_elements() if c.get_tag() == "DEAT"]
    assert len(deats) == 1
    assert [g for g in deats[0].get_child_elements() if g.get_tag() == "DATE"] != []


def test_death_marker_on_burial_only_child() -> None:
    # A definite-dead child with only a BURI (no DEAT): BURI already marks them,
    # so the marker step must not add a bare DEAT; the BURI/DATE must be kept.
    text = (
        "0 HEAD\n"
        "1 CHAR UTF-8\n"
        "0 @I1@ INDI\n"
        "1 NAME Parent /Anch/\n"
        "1 SEX M\n"
        "1 BIRT\n"
        "2 DATE 1880\n"
        "1 DEAT\n"
        "2 DATE 1910\n"
        "1 FAMS @F1@\n"
        "0 @I2@ INDI\n"
        "1 NAME Child /Anch/\n"
        "1 SEX M\n"
        "1 BURI\n"
        "2 DATE 1955\n"
        "1 FAMC @F1@\n"
        "0 @F1@ FAM\n"
        "1 HUSB @I1@\n"
        "1 CHIL @I2@\n"
        "0 TRLR\n"
    )
    parser = run(text, now=NOW, mode="annotate")
    root = parser.get_root_element()
    i2 = [el for el in root.get_child_elements() if el.get_pointer() == "@I2@"][0]
    assert [c for c in i2.get_child_elements() if c.get_tag() == "DEAT"] == []
    buri = [c for c in i2.get_child_elements() if c.get_tag() == "BURI"]
    assert len(buri) == 1
    dates = [g for g in buri[0].get_child_elements() if g.get_tag() == "DATE"]
    assert len(dates) == 1 and dates[0].get_value() == "1955"


# ---------------------------------------------------------------------------
# NOTE — a German provenance line in HEAD, added once (idempotent on double-run).
# ---------------------------------------------------------------------------
def test_provenance_note_in_head() -> None:
    text = "0 HEAD\n1 CHAR UTF-8\n0 @I1@ INDI\n1 NAME A /X/\n0 TRLR\n"
    out = dump(run(text, now=NOW, mode="annotate"))
    head = out.split("0 HEAD", 1)[1].split("\n0 @", 1)[0]
    assert "EST-Band" in head
    assert "gestzt (EST-Band)".replace("\u00e4", "a") in head or "geschätzt" in head


def test_provenance_note_idempotent() -> None:
    text = "0 HEAD\n1 CHAR UTF-8\n0 @I1@ INDI\n1 NAME A /X/\n0 TRLR\n"
    a = dump(run(text, now=NOW, mode="annotate"))
    b = dump(run(a, now=NOW, mode="annotate"))
    assert a == b


# ---------------------------------------------------------------------------
# Idempotency of the whole annotate pipeline (a second run is byte-identical).
# ---------------------------------------------------------------------------
def test_annotate_idempotent_end_to_end() -> None:
    a = dump(run(_est_anchor_tree(), now=NOW, mode="annotate"))
    b = dump(run(a, now=NOW, mode="annotate"))
    assert a == b


# ---------------------------------------------------------------------------
# Report — annotate mode still writes the audit CSV (when a path is given); no
# one is classified private (all rows "no"), yet estimates are still recorded.
# ---------------------------------------------------------------------------
def test_annotate_report_writes_rows_with_estimates(tmp_path: Path) -> None:
    text = _est_anchor_tree()
    report = tmp_path / "report.csv"
    root = parse(text).get_root_element()
    Anonymizer(now=NOW, mode="annotate", report_path=report).anonymize(root)
    assert report.exists()
    rows = [ln for ln in report.read_text(encoding="utf-8").splitlines() if ln]
    header, *body = rows
    private_idx = header.split(",").index("private")
    for ln in body:
        assert ln.split(",")[private_idx] == "no"


# ---------------------------------------------------------------------------
# CLI — the --annotate flag toggles mode; privacy flags are ignored silently.
# ---------------------------------------------------------------------------
def test_cli_annotate_flag_writes_output(tmp_path: Path) -> None:
    from gedwerk.anonymize.cli import main

    src = tmp_path / "in.ged"
    out = tmp_path / "out.ged"
    src.write_text(_est_anchor_tree(), encoding="utf-8")
    rc = main([str(src), str(out), "--annotate", "--no-uuid-suffix", "--renumber-ids"])
    assert rc == 0
    body = out.read_text(encoding="utf-8")
    assert "Child /Anch/" in body
    assert "EST-Band" in body
    assert "EST BET" in body
    # No renumbering in annotate mode.
    assert "@I3@" in body


def test_cli_default_is_privacy_mode(tmp_path: Path) -> None:
    from gedwerk.anonymize.cli import main

    src = tmp_path / "in.ged"
    out = tmp_path / "out.ged"
    src.write_text(_est_anchor_tree(), encoding="utf-8")
    rc = main([str(src), str(out)])
    assert rc == 0
    body = out.read_text(encoding="utf-8")
    # Default (privacy) must not carry the annotate provenance note or EST bands.
    assert "EST-Band" not in body


# ---------------------------------------------------------------------------
# Pipeline — invalid mode raises ValueError; default is "privacy"; the two
# transformer lists branch correctly.
# ---------------------------------------------------------------------------
def test_invalid_mode_raises() -> None:
    with pytest.raises(ValueError, match="mode"):
        Anonymizer(now=NOW, mode="bogus")


def test_mode_field_defaults_to_privacy() -> None:
    assert Anonymizer(now=NOW).mode == "privacy"


def test_default_transformers_branches() -> None:
    a = Anonymizer(now=NOW, mode="annotate")
    ann = [type(t).__name__ for t in a._default_transformers({})]
    assert "DeathMarkerTransformer" in ann
    assert "ProvenanceNoteTransformer" in ann
    assert "EstimateBirthTransformer" in ann
    assert "SensitiveDataTransformer" not in ann
    assert "IndividualTransformer" not in ann
    assert "UuidSuffixTransformer" not in ann

    p = Anonymizer(now=NOW, estimate_birth=True)
    priv = [type(t).__name__ for t in p._default_transformers({})]
    assert "SensitiveDataTransformer" in priv
    assert "IndividualTransformer" in priv
    assert "EstimateBirthTransformer" in priv
    assert "DeathMarkerTransformer" not in priv
    assert "ProvenanceNoteTransformer" not in priv
