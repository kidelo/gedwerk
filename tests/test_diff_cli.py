"""Tests for the ``gedwerk-diff`` CLI wiring."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gedwerk.diff.cli import main

JOHN = "0 @I1@ INDI\n1 NAME John /Doe/\n1 SEX M\n1 BIRT\n2 DATE 1900\n"
MARY = "0 @I2@ INDI\n1 NAME Mary /Doe/\n1 SEX F\n1 BIRT\n2 DATE 1905\n"


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])
    assert exc_info.value.code == 0
    assert "gedwerk-diff" in capsys.readouterr().out


def test_cli_identical_returns_zero(tmp_path: Path) -> None:
    a = _write(tmp_path / "a.ged", JOHN)
    b = _write(tmp_path / "b.ged", JOHN)
    assert main([str(a), str(b)]) == 0


def test_cli_missing_file_returns_two() -> None:
    assert main(["/no/such/a.ged", "/no/such/b.ged"]) == 2


def test_cli_differing_no_flag_returns_zero(tmp_path: Path) -> None:
    a = _write(tmp_path / "a.ged", JOHN)
    b = _write(tmp_path / "b.ged", JOHN + MARY)
    assert main([str(a), str(b)]) == 0


def test_cli_differing_with_exit_flag_returns_one(tmp_path: Path) -> None:
    a = _write(tmp_path / "a.ged", JOHN)
    b = _write(tmp_path / "b.ged", JOHN + MARY)
    assert main([str(a), str(b), "--exit-code"]) == 1


def test_cli_json_is_valid(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    a = _write(tmp_path / "a.ged", JOHN)
    b = _write(tmp_path / "b.ged", JOHN + MARY)
    assert main([str(a), str(b), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert set(data) == {"added", "removed", "changed"}
    assert len(data["added"]) == 1


def test_cli_invalid_return_two(tmp_path: Path) -> None:
    a = _write(tmp_path / "a.ged", "not valid gedcom at all")
    b = _write(tmp_path / "b.ged", "also not valid")
    assert main([str(a), str(b)]) == 2
