"""Tests for ``gedwerk-viz`` CLI wiring + PDF rendering."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import EXAMPLES, run

from gedwerk.viz.cli import main

PEDIGREE = EXAMPLES / "pedigree.ged"


def _audit(tmp_path: Path) -> Path:
    csv = tmp_path / "audit.csv"
    run(PEDIGREE.read_text(encoding="utf-8"), report_path=csv, estimate_birth=True)
    return csv


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])
    assert exc_info.value.code == 0
    assert "gedwerk-viz" in capsys.readouterr().out


def test_cli_missing_source_returns_two(tmp_path: Path) -> None:
    assert main(["/nonexistent/x.ged", str(tmp_path / "audit.csv")]) == 2


def test_cli_missing_audit_returns_two(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(PEDIGREE), "/nonexistent/audit.csv"]) == 2


def test_cli_success_writes_pdf(tmp_path: Path) -> None:
    csv = _audit(tmp_path)
    out = tmp_path / "report.pdf"
    assert main([str(PEDIGREE), str(csv), "-o", str(out)]) == 0
    assert out.exists()
    assert out.stat().st_size > 0


def test_cli_pdf_is_two_pages_and_metadata(tmp_path: Path) -> None:
    csv = _audit(tmp_path)
    out = tmp_path / "report.pdf"
    assert main([str(PEDIGREE), str(csv), "-o", str(out), "--title", "Smoke"]) == 0
    from pypdf import PdfReader

    reader = PdfReader(str(out))
    assert len(reader.pages) == 2
    meta = reader.metadata
    assert meta is not None
    assert meta.title == "Smoke"
    assert "gedwerk" in (meta.author or "")
    assert meta.subject == "gedwerk deep-insights report"
    assert meta.creator is not None and "gedwerk" in meta.creator


def test_cli_warns_when_no_estimates(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """An audit CSV with no estimates emits a friendly stderr hint."""
    import logging

    src = tmp_path / "src.ged"
    src.write_text(PEDIGREE.read_text(encoding="utf-8"), encoding="utf-8")
    csv = tmp_path / "audit.csv"
    # run WITHOUT --estimate-birth so no estimates land in the audit CSV
    run(PEDIGREE.read_text(encoding="utf-8"), report_path=csv, estimate_birth=False)
    with caplog.at_level(logging.WARNING, logger="gedwerk.viz"):
        ret = main([str(src), str(csv), "-o", str(tmp_path / "r.pdf")])
    assert ret == 0
    joined = "\n".join(r.message for r in caplog.records if r.levelno >= logging.WARNING)
    assert "--estimate-birth" in joined


def test_cli_no_hash_still_works(tmp_path: Path) -> None:
    csv = _audit(tmp_path)
    out = tmp_path / "report.pdf"
    assert main([str(PEDIGREE), str(csv), "-o", str(out), "--no-hash"]) == 0
    assert out.exists()


def test_cli_default_output_path(tmp_path: Path) -> None:
    csv = _audit(tmp_path)
    src = tmp_path / "src.ged"
    src.write_text(PEDIGREE.read_text(encoding="utf-8"), encoding="utf-8")
    assert main([str(src), str(csv)]) == 0
    assert (tmp_path / "src_viz.pdf").exists()


def test_cli_bad_gedcom_returns_two(tmp_path: Path) -> None:
    bad = tmp_path / "bad.ged"
    bad.write_text("not a gedcom\nfile at all\n", encoding="utf-8")
    assert main([str(bad), str(tmp_path / "audit.csv")]) == 2


def test_cli_non_utf8_audit_returns_two(tmp_path: Path) -> None:
    """A non-UTF-8 audit CSV (e.g. Latin-1 bytes) must exit 2, not crash with
    an uncaught ``UnicodeDecodeError`` traceback — the CLI contract promises
    exit 2 on an unreadable file."""
    bad = tmp_path / "bad.csv"
    # 0xE9 is a Latin-1 byte (é) that is not valid UTF-8.
    bad.write_bytes(
        b"pointer,name,sex,birth,death,estimated_birth,est_confidence,est_note,est_anchor_kinds,private\n@I1@,J\xe9,M,1900,,,\n"
    )
    src = tmp_path / "src.ged"
    src.write_text(PEDIGREE.read_text(encoding="utf-8"), encoding="utf-8")
    assert main([str(src), str(bad)]) == 2
