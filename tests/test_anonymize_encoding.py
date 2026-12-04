"""Tests for encoding handling, the CHAR line, the media sweep and the
post-validation safety net of ``gedwerk-anonymize``."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from conftest import EXAMPLES, dump, run
from gedcom.parser import Parser

from gedwerk.anonymize.cli import main

NOW = "2020-01-01"
REF = date(2026, 1, 1)


def _write_cp1252(path: Path, char: str = "ANSI") -> Path:
    text = (
        "0 HEAD\n"
        "1 GEDC\n"
        "2 VERS 5.5\n"
        f"1 CHAR {char}\n"
        "0 @I1@ INDI\n"
        "1 NAME Anna /M\xfcller/\n"
        "1 SEX F\n"
        "1 BIRT\n"
        "2 DATE 1900-01-01\n"
        "1 DEAT\n"
        "2 DATE 1970-01-01\n"
        "0 TRLR\n"
    )
    # Encode via latin-1 so 0xFC lands on the cp1252 ü slot.
    path.write_bytes(text.encode("latin-1"))
    return path


def _read_out(path: Path) -> str:
    parser = Parser()
    with path.open("rb") as handle:
        parser.parse(handle, strict=True)
    return parser.get_root_element().to_gedcom_string(recursive=True)


# ---------------------------------------------------------------------------
# encoding
# ---------------------------------------------------------------------------


def test_cli_cp1252_input_runs_and_is_utf8_output(tmp_path: Path) -> None:
    src = _write_cp1252(tmp_path / "in.ged")
    out = tmp_path / "out.ged"
    assert main([str(src), str(out), "--reference-date", NOW, "--no-report"]) == 0
    raw = out.read_bytes()
    text = _read_out(out)
    assert "Anna /Müller/" in text
    assert "CHAR UTF-8" in text
    # The output is valid UTF-8 at the byte level.
    raw.decode("utf-8")


def test_cli_encoding_forced_cp1252(tmp_path: Path) -> None:
    src = _write_cp1252(tmp_path / "in.ged")
    out = tmp_path / "out.ged"
    assert (
        main(
            [
                str(src),
                str(out),
                "--reference-date",
                NOW,
                "--no-report",
                "--encoding",
                "cp1252",
            ]
        )
        == 0
    )
    text = _read_out(out)
    assert "Anna /Müller/" in text


def test_cli_encoding_forced_utf8_rejects_cp1252(tmp_path: Path) -> None:
    src = _write_cp1252(tmp_path / "in.ged")
    out = tmp_path / "out.ged"
    assert (
        main(
            [
                str(src),
                str(out),
                "--reference-date",
                NOW,
                "--no-report",
                "--encoding",
                "utf-8",
            ]
        )
        == 1
    )
    assert not out.exists()


def test_cli_utf8_input_stays_utf8(tmp_path: Path) -> None:
    src = tmp_path / "in.ged"
    src.write_text(
        "0 HEAD\n1 GEDC\n2 VERS 5.5\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME Anna /Müller/\n1 SEX F\n"
        "1 BIRT\n2 DATE 1900-01-01\n1 DEAT\n2 DATE 1970-01-01\n"
        "0 TRLR\n",
        encoding="utf-8",
    )
    out = tmp_path / "out.ged"
    assert main([str(src), str(out), "--reference-date", NOW, "--no-report"]) == 0
    text = _read_out(out)
    assert "Anna /Müller/" in text
    assert "CHAR UTF-8" in text


def test_cli_encoding_flag_accepted_by_other_clis(tmp_path: Path) -> None:
    src = tmp_path / "in.ged"
    src.write_text("0 HEAD\n0 @I1@ INDI\n1 NAME A /B/\n0 TRLR\n", encoding="utf-8")
    from gedwerk.analyze.cli import main as analyze_main
    from gedwerk.diff.cli import main as diff_main

    assert analyze_main([str(src), "validate", "--encoding", "auto"]) == 0
    assert diff_main([str(src), str(src), "--encoding", "auto"]) == 0


# ---------------------------------------------------------------------------
# CHAR line in privacy mode
# ---------------------------------------------------------------------------


def test_privacy_mode_no_char_in_input_gets_utf8(tmp_path: Path) -> None:
    src = tmp_path / "in.ged"
    src.write_text(
        "0 HEAD\n1 GEDC\n2 VERS 5.5\n"
        "0 @I1@ INDI\n1 NAME Old /Person/\n1 SEX M\n"
        "1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1970\n"
        "0 TRLR\n",
        encoding="utf-8",
    )
    out = tmp_path / "out.ged"
    assert main([str(src), str(out), "--reference-date", NOW, "--no-report"]) == 0
    text = _read_out(out)
    assert "CHAR UTF-8" in text
    assert text.count("CHAR") == 1


def test_privacy_mode_ansi_char_is_replaced_not_duplicated(tmp_path: Path) -> None:
    src = _write_cp1252(tmp_path / "in.ged", char="ANSI")
    out = tmp_path / "out.ged"
    assert main([str(src), str(out), "--reference-date", NOW, "--no-report"]) == 0
    text = _read_out(out)
    assert "CHAR UTF-8" in text
    assert "CHAR ANSI" not in text


def test_privacy_char_idempotent_double_run(tmp_path: Path) -> None:
    src = _write_cp1252(tmp_path / "in.ged")
    one = tmp_path / "one.ged"
    two = tmp_path / "two.ged"
    flags = ["--reference-date", NOW, "--no-report"]
    assert main([str(src), str(one), *flags]) == 0
    assert main([str(one), str(two), *flags]) == 0
    assert one.read_bytes() == two.read_bytes()


def test_annotate_mode_does_not_touch_char(tmp_path: Path) -> None:
    # Annotate mode is a 1:1 passthrough: HEAD stays untouched, so a CHAR
    # ANSI declaration survives, and the output file is still UTF-8 text.
    src = _write_cp1252(tmp_path / "in.ged", char="ANSI")
    out = tmp_path / "out.ged"
    assert main([str(src), str(out), "--reference-date", NOW, "--no-report", "--annotate"]) == 0
    text = _read_out(out)
    assert "CHAR ANSI" in text
    assert "CHAR UTF-8" not in text
    out.read_bytes().decode("utf-8")


# ---------------------------------------------------------------------------
# media sweep (FACI / FMIT / OBJE / FILE)
# ---------------------------------------------------------------------------


def test_privacy_media_lines_never_survive() -> None:
    text = (
        "0 HEAD\n1 GEDC\n2 VERS 5.5\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME Hans /Beispiel/\n1 SEX M\n"
        "1 BIRT\n2 DATE 1900-01-01\n1 DEAT\n2 DATE 1970-01-01\n"
        "1 OBJE @O1@\n"
        "1 NOTE some note\n"
        "1 FACI\n2 FILE C:\\Users\\max\\Bilder\\photo.tif\n"
        "2 FORM image/tiff\n2 FMIT image/tiff\n2 OBJE @O1@\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I2@\n1 OBJE @O2@\n"
        "1 MARR\n2 DATE 1950\n"
        "0 @I2@ INDI\n1 NAME Ida /Beispiel/\n1 SEX F\n"
        "1 BIRT\n2 DATE 1902-01-01\n1 DEAT\n2 DATE 1972-01-01\n"
        "0 @O1@ OBJE\n1 FILE C:\\Users\\max\\Bilder\\photo.tif\n2 FMIT image/tiff\n"
        "0 @O2@ OBJE\n1 FILE shared.tif\n"
        "0 TRLR\n"
    )
    parser = run(text, now=REF)
    out = dump(parser)
    # No media sub-lines or media records survive.
    assert "FACI" not in out
    assert "FMIT" not in out
    assert "OBJE" not in out
    assert "FILE" not in out
    assert "photo.tif" not in out
    pointers = {
        c.get_pointer() for c in parser.get_root_element().get_child_elements() if c.get_pointer()
    }
    assert "@O1@" not in pointers and "@O2@" not in pointers


def test_annotate_media_passthrough() -> None:
    text = (
        "0 HEAD\n1 GEDC\n2 VERS 5.5\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME Hans /Beispiel/\n1 SEX M\n"
        "1 BIRT\n2 DATE 1900-01-01\n1 DEAT\n2 DATE 1970-01-01\n"
        "1 OBJE @O1@\n"
        "1 FACI\n2 FILE C:\\Users\\max\\Bilder\\photo.tif\n"
        "2 FORM image/tiff\n"
        "0 @O1@ OBJE\n1 FILE C:\\Users\\max\\Bilder\\photo.tif\n"
        "0 TRLR\n"
    )
    parser = run(text, now=REF, mode="annotate")
    out = dump(parser)
    assert "FACI" in out
    assert "photo.tif" in out
    assert "@O1@ OBJE" in out


# ---------------------------------------------------------------------------
# post-validation safety net
# ---------------------------------------------------------------------------


def test_cli_post_validation_catches_dangling_ref(tmp_path: Path) -> None:
    src = tmp_path / "in.ged"
    src.write_text(
        "0 HEAD\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1980\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n1 CHIL @I999@\n"
        "0 TRLR\n",
        encoding="utf-8",
    )
    out = tmp_path / "out.ged"
    assert main([str(src), str(out), "--reference-date", NOW, "--no-report"]) == 1
    # The output file is still written (it is the audit artifact).
    assert out.exists()


def test_cli_post_validation_clean_file_returns_zero(tmp_path: Path) -> None:
    src = EXAMPLES / "pedigree.ged"
    out = tmp_path / "out.ged"
    assert main([str(src), str(out), "--reference-date", NOW, "--no-report"]) == 0
    assert out.exists()
