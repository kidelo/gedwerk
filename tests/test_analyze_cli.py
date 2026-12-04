"""Tests for ``gedwerk-analyze`` CLI wiring."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import EXAMPLES

from gedwerk.analyze.cli import main

PEDIGREE = EXAMPLES / "pedigree.ged"


def test_cli_version(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])
    assert exc_info.value.code == 0
    assert "gedwerk-analyze" in capsys.readouterr().out


def test_cli_stats_returns_zero() -> None:
    assert main([str(PEDIGREE), "stats"]) == 0


def test_cli_validate_returns_zero_clean() -> None:
    assert main([str(PEDIGREE), "validate"]) == 0


def test_cli_missing_file_returns_two(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["/nonexistent/path/file.ged"]) == 2


def test_cli_stats_json_parsable(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(PEDIGREE), "stats", "--json"]) == 0
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["individuals"] == 9
    assert data["families"] == 5
    assert data["sex"]["M"] == 5


def test_cli_validate_json_parsable(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(PEDIGREE), "validate", "--json"]) == 0
    out = capsys.readouterr().out
    data = json.loads(out)
    assert "errors" in data
    assert "warnings" in data


def test_cli_validate_broken_returns_one(tmp_path: Path) -> None:
    # A file with a dangling CHIL reference → error → exit code 1.
    bad = tmp_path / "bad.ged"
    bad.write_text(
        "0 HEAD\n"
        "1 CHAR UTF-8\n"
        "0 @I1@ INDI\n"
        "1 NAME John /Doe/\n"
        "1 BIRT\n2 DATE 1900\n"
        "1 DEAT\n2 DATE 1980\n"
        "0 @F1@ FAM\n"
        "1 HUSB @I1@\n"
        "1 CHIL @I999@\n"
        "0 TRLR\n",
        encoding="utf-8",
    )
    assert main([str(bad), "validate"]) == 1


def test_cli_quiet_stats_emits_nothing_text(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(PEDIGREE), "stats", "--quiet"]) == 0
    assert capsys.readouterr().out == ""


def test_cli_default_mode_is_stats() -> None:
    # No mode argument → defaults to "stats" → exit code 0 on a valid file.
    assert main([str(PEDIGREE)]) == 0
