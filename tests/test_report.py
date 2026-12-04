"""Tests for the per-person audit report (written by default, ``--no-report``)."""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

from conftest import EXAMPLES, run

NOW = date(2020, 1, 1)


def _read_report(path: Path) -> dict[str, dict[str, str]]:
    """Read a report CSV into {pointer: row}."""
    rows = {}
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            row["pointer"] = row["pointer"].strip()
            rows[row["pointer"]] = row
    return rows


def test_report_written_for_every_individual(tmp_path) -> None:
    out = tmp_path / "report.csv"
    text = (
        "0 @I1@ INDI\n1 NAME John Michael /Smith/\n1 SEX M\n1 BIRT\n2 DATE 12 JAN 1927\n"
        "1 DEAT\n2 DATE 15 MAR 1985\n"
        "0 @I2@ INDI\n1 NAME Bob\n1 SEX M\n1 BIRT\n2 DATE 1990\n"
        "0 TRLR\n"
    )
    run(text, NOW, report_path=out)
    assert out.exists()
    rows = _read_report(out)
    assert set(rows) == {"@I1@", "@I2@"}
    i1 = rows["@I1@"]
    assert i1["name"] == "John Michael /Smith/"
    assert i1["birth"] == "12 JAN 1927"
    assert i1["death"].startswith("15 MAR 1985")
    assert i1["private"] == "no"
    # A 1990 person (born within 75 years) is private.
    assert rows["@I2@"]["private"] == "yes"
    # Private names are anonymized in the final column.
    assert "Bob" not in rows["@I2@"]["final_name"]


def test_report_is_off_by_default(tmp_path) -> None:
    out = tmp_path / "report.csv"
    text = "0 @I1@ INDI\n1 NAME A /B/\n1 BIRT\n2 DATE 1900\n0 TRLR\n"
    run(text, NOW)
    assert not out.exists()


def test_report_shows_estimate_and_original(tmp_path) -> None:
    out = tmp_path / "report.csv"
    text = (
        "0 @M@ INDI\n1 NAME Mom\n1 SEX F\n1 BIRT\n2 DATE 1900\n"
        "0 @T@ INDI\n1 NAME Kid\n1 SEX M\n"
        "0 @F1@ FAM\n1 WIFE @M@\n1 CHIL @T@\n0 TRLR\n"
    )
    run(text, NOW, estimate_birth=True, report_path=out)
    rows = _read_report(out)
    kid = rows["@T@"]
    # Person had no birth year originally; got an estimate.
    assert kid["birth"] == ""
    assert kid["estimated_birth"] == "1920"  # mother's (1900) child window
    assert kid["est_confidence"] in {"low", "medium", "high"}
    assert "1" in kid["est_note"] or "anch" in kid["est_note"]


def test_report_shows_skip_reason_when_no_anchor(tmp_path) -> None:
    out = tmp_path / "report.csv"
    text = "0 @I1@ INDI\n1 NAME Lonely\n1 SEX F\n0 TRLR\n"
    run(text, NOW, estimate_birth=True, report_path=out)
    rows = _read_report(out)
    assert rows["@I1@"]["estimated_birth"] == ""
    assert rows["@I1@"]["est_note"]  # e.g. 'no usable anchors'


def test_report_on_pedigree_has_names_and_private_flag(tmp_path) -> None:
    src = EXAMPLES / "pedigree.ged"
    out = tmp_path / "report.csv"
    parser_source = (src).read_text(encoding="utf-8")
    run(parser_source, NOW, report_path=out)
    rows = _read_report(out)
    # Every named person in the pedigree appears.
    assert "@I1@" in rows
    # The living son (born 1955) is private.
    assert rows["@I3@"]["private"] == "yes"
    # The grandfather (born 1927, deceased) is kept.
    assert rows["@I1@"]["private"] == "no"
    # Kept person retains their real name in the final column.
    assert "John Michael" in rows["@I1@"]["final_name"]
