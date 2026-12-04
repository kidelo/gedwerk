"""Tests for ``gedwerk-analyze --csv`` and ``--fix-mojibake`` CLI wiring."""

from pathlib import Path

from conftest import EXAMPLES

from gedwerk.analyze.cli import main

PEDIGREE = EXAMPLES / "pedigree.ged"


def test_cli_export_csv(tmp_path: Path) -> None:
    out = tmp_path / "out.csv"
    assert main([str(PEDIGREE), "export", "--csv", str(out)]) == 0
    assert out.exists()
    assert "@I1@" in out.read_text(encoding="utf-8")


def test_cli_export_json(tmp_path: Path, capsys) -> None:
    import json

    assert main([str(PEDIGREE), "export", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["individuals"][0]["pointer"] == "@I1@"


def test_cli_fix_mojibake(tmp_path: Path) -> None:
    src = tmp_path / "mojibake.ged"
    # UTF-8 bytes read as CP1252 -> garbled text.
    garbled = "Müller".encode().decode("cp1252")
    text = f"0 HEAD\n1 CHAR UTF-8\n0 @I1@ INDI\n1 NAME {garbled}\n0 TRLR\n"
    src.write_bytes(text.encode("utf-8"))
    assert main([str(src), "--fix-mojibake"]) == 0


def test_cli_export_requires_csv_or_json(tmp_path: Path) -> None:
    assert main([str(PEDIGREE), "export"]) == 2
