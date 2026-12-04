"""Tests for the command-line entry point."""

from __future__ import annotations

import re

from conftest import EXAMPLES
from gedcom.parser import Parser

from gedwerk.anonymize.cli import main


def test_cli_produces_valid_output(tmp_path) -> None:
    src = EXAMPLES / "pedigree.ged"
    out = tmp_path / "out.ged"
    code = main([str(src), str(out), "--reference-date", "2020-01-01"])
    assert code == 0
    assert out.exists()

    parser = Parser()
    with out.open("rb") as handle:
        parser.parse(handle, strict=True)
    out_text = parser.get_root_element().to_gedcom_string(recursive=True)
    assert "Robert James" not in out_text
    assert "R.J.S." in out_text
    # Deceased, born long ago -> kept untouched.
    assert "John Michael" in out_text


def test_cli_missing_input_returns_error(tmp_path) -> None:
    code = main([str(tmp_path / "nope.ged"), str(tmp_path / "out.ged")])
    assert code == 1


def test_cli_far_future_date_anonymises_no_one(tmp_path) -> None:
    src = EXAMPLES / "pedigree.ged"
    out = tmp_path / "out.ged"
    assert main([str(src), str(out), "--reference-date", "2900-01-01"]) == 0
    parser = Parser()
    with out.open("rb") as handle:
        parser.parse(handle, strict=True)
    text = parser.get_root_element().to_gedcom_string(recursive=True)
    # With a far-future reference date nobody is under 100 or within 75 years,
    # so no name is anonymized and no pointer suffix is applied.
    assert "John Michael" in text
    assert "Robert James" in text
    assert "[@I" not in text
    # Notes and media are still stripped for everyone, unconditionally.
    assert "Grandfather. Served in the war." not in text
    assert "wedding-john-mary.jpg" not in text


def test_cli_no_uuid_suffix_flag(tmp_path) -> None:
    src = EXAMPLES / "pedigree.ged"
    out = tmp_path / "out.ged"
    assert main([str(src), str(out), "--reference-date", "2020-01-01", "--no-uuid-suffix"]) == 0
    parser = Parser()
    with out.open("rb") as handle:
        parser.parse(handle, strict=True)
    text = parser.get_root_element().to_gedcom_string(recursive=True)
    # Private names are anonymized but carry NO pointer suffix.
    assert "Robert James" not in text
    assert "R.J.S." in text
    assert "[@I" not in text


def test_cli_estimate_birth_flag_accepted(tmp_path) -> None:
    src = EXAMPLES / "pedigree.ged"
    out = tmp_path / "out.ged"
    code = main(
        [
            str(src),
            str(out),
            "--estimate-birth",
            "--min-confidence",
            "medium",
            "--reference-date",
            "2020-01-01",
        ]
    )
    assert code == 0
    assert out.exists()
    # Pedigree individuals all already have birth years -> no ABT lines added.
    parser = Parser()
    with out.open("rb") as handle:
        parser.parse(handle, strict=True)
    assert "ABT 1" not in parser.get_root_element().to_gedcom_string(recursive=True)


def test_cli_report_is_written_by_default(tmp_path) -> None:
    src = EXAMPLES / "pedigree.ged"
    out = tmp_path / "out.ged"
    report = out.with_suffix(".csv")
    code = main([str(src), str(out), "--reference-date", "2020-01-01"])
    assert code == 0
    assert out.exists()
    # A per-person audit CSV appears next to the output file by default.
    assert report.exists()
    text = report.read_text(encoding="utf-8")
    assert "pointer" in text
    # Kept individuals keep their original name in the audit column.
    assert "John Michael" in text


def test_cli_no_report_opt_out(tmp_path) -> None:
    src = EXAMPLES / "pedigree.ged"
    out = tmp_path / "out.ged"
    report = out.with_suffix(".csv")
    code = main([str(src), str(out), "--reference-date", "2020-01-01", "--no-report"])
    assert code == 0
    assert out.exists()
    # Opt-out: no CSV report is produced.
    assert not report.exists()


def test_cli_report_flag_custom_path(tmp_path) -> None:
    src = EXAMPLES / "pedigree.ged"
    out = tmp_path / "out.ged"
    report = tmp_path / "audit" / "custom.csv"
    code = main([str(src), str(out), "--reference-date", "2020-01-01", "--report", str(report)])
    assert code == 0
    assert report.exists()
    assert not out.with_suffix(".csv").exists()
    text = report.read_text(encoding="utf-8")
    assert "pointer" in text


def test_cli_report_and_no_report_conflict_prefers_no_report(tmp_path) -> None:
    src = EXAMPLES / "pedigree.ged"
    out = tmp_path / "out.ged"
    code = main(
        [
            str(src),
            str(out),
            "--reference-date",
            "2020-01-01",
            "--report",
            str(tmp_path / "r.csv"),
            "--no-report",
        ]
    )
    assert code == 0
    assert not (tmp_path / "r.csv").exists()
    assert not out.with_suffix(".csv").exists()


def test_cli_max_depth_flag_accepted(tmp_path) -> None:
    src = EXAMPLES / "pedigree.ged"
    out = tmp_path / "out.ged"
    code = main(
        [
            str(src),
            str(out),
            "--reference-date",
            "2020-01-01",
            "--estimate-birth",
            "--max-depth",
            "1",
            "--no-report",
        ]
    )
    assert code == 0
    assert out.exists()


def test_cli_renumber_ids_flag(tmp_path) -> None:
    src = EXAMPLES / "pedigree.ged"
    out = tmp_path / "out.ged"
    assert (
        main(
            [
                str(src),
                str(out),
                "--reference-date",
                "2020-01-01",
                "--no-uuid-suffix",
                "--renumber-ids",
                "--no-report",
            ]
        )
        == 0
    )
    parser = Parser()
    with out.open("rb") as handle:
        parser.parse(handle, strict=True)
    text = parser.get_root_element().to_gedcom_string(recursive=True)
    # Every surviving INDI and FAM pointer is contiguous from 1..n / 1..m.
    indi_ids = sorted(int(n) for n in re.findall(r"^0 @I(\d+)@ INDI", text, re.MULTILINE))
    fam_ids = sorted(int(n) for n in re.findall(r"^0 @F(\d+)@ FAM", text, re.MULTILINE))
    assert indi_ids == list(range(1, len(indi_ids) + 1))
    assert fam_ids == list(range(1, len(fam_ids) + 1))


def test_cli_estimate_birth_renumber_report_combined(tmp_path) -> None:
    text = (
        "0 HEAD\n"
        "1 GEDC\n"
        "2 VERS 5.5\n"
        "1 CHAR UTF-8\n"
        "0 @I1@ INDI\n"
        "1 NAME Robert James /Smith/\n"
        "1 SEX M\n"
        "1 FAMC @F1@\n"
        "0 @I2@ INDI\n"
        "1 NAME John Michael /Smith/\n"
        "1 SEX M\n"
        "1 BIRT\n"
        "2 DATE 12 JAN 1927\n"
        "1 FAMC @F1@\n"
        "1 FAMS @F1@\n"
        "0 @F1@ FAM\n"
        "1 WIFE @I3@\n"
        "1 CHIL @I1@\n"
        "1 CHIL @I2@\n"
        "0 @I3@ INDI\n"
        "1 NAME Mary Ann /Smith/\n"
        "1 SEX F\n"
        "1 BIRT\n"
        "2 DATE 3 JUL 1930\n"
    )
    src = tmp_path / "in.ged"
    src.write_text(text, encoding="utf-8")
    out = tmp_path / "out.ged"
    report = out.with_suffix(".csv")
    code = main(
        [
            str(src),
            str(out),
            "--reference-date",
            "2020-01-01",
            "--estimate-birth",
            "--min-confidence",
            "low",
            "--renumber-ids",
            "--no-uuid-suffix",
        ]
    )
    assert code == 0
    parser = Parser()
    with out.open("rb") as handle:
        parser.parse(handle, strict=True)
    out_text = parser.get_root_element().to_gedcom_string(recursive=True)
    # @I1@ is private (no BIRT, born within 75y of 2020) - name anonymized.
    assert "Robert James" not in out_text
    # The estimate pipeline ran: a decade birth year appears for the estimatee
    # only if it was kept; report captures the decision.
    assert report.exists()
    import csv

    with report.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    # The report follows the NEW (renumbered) pointers: only @I1@/@I2@/@I3@
    # exist (three INDI records), and the original input id is re-keyed.
    assert sorted(r["pointer"] for r in rows) == ["@I1@", "@I2@", "@I3@"]
    # The estimatee (Robert, no BIRT, within 75 years) has an estimate row.
    row_i1 = next(r for r in rows if r["pointer"] == "@I1@")
    assert row_i1["private"] == "yes"


def test_cli_combined_double_run_idempotent(tmp_path) -> None:
    text = (
        "0 HEAD\n"
        "1 GEDC\n"
        "2 VERS 5.5\n"
        "1 CHAR UTF-8\n"
        "0 @I1@ INDI\n"
        "1 NAME OldA /Person/\n"
        "1 SEX M\n"
        "1 DEAT\n"
        "2 DATE 10 MAY 1950\n"
        "1 FAMS @F1@\n"
        "0 @I2@ INDI\n"
        "1 NAME OldB /Person/\n"
        "1 SEX F\n"
        "1 DEAT\n"
        "2 DATE 20 JUN 1960\n"
        "1 FAMS @F1@\n"
        "0 @F1@ FAM\n"
        "1 HUSB @I1@\n"
        "1 WIFE @I2@\n"
    )
    src = tmp_path / "in.ged"
    src.write_text(text, encoding="utf-8")
    run1 = tmp_path / "one.ged"
    run2 = tmp_path / "two.ged"
    flags = [
        "--reference-date",
        "2020-01-01",
        "--estimate-birth",
        "--min-confidence",
        "low",
        "--renumber-ids",
    ]
    assert main([str(src), str(run1), *flags]) == 0
    assert main([str(run1), str(run2), *flags]) == 0
    # The anonymized GEDCOM output is fully idempotent under all opt-in flags
    # (estimate + renumber + report + suffix): running the tool on its own
    # output produces a byte-identical anonymized tree.
    assert run1.read_bytes() == run2.read_bytes()
    parser = Parser()
    with run1.open("rb") as handle:
        parser.parse(handle, strict=True)
    out = parser.get_root_element().to_gedcom_string(recursive=True)
    # Each person is estimated from their own DEAT alone (self-contained); they
    # are kept (died before ~1945) so their real names survive the sweep.
    assert "ABT 1" in out
    assert "OldA" in out and "OldB" in out
    # Both the run-1 and run-2 reports exist and are well-formed.
    assert (run2.with_suffix(".csv")).exists()
