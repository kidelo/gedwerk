"""Tests for ``gedwerk.core.export`` — CSV/JSON export of individuals/families."""

from __future__ import annotations

import json
from pathlib import Path

from conftest import parse

from gedwerk.core.export import export_individual_rows, export_json


def _pedigree_text() -> str:
    return (
        "0 HEAD\n"
        "1 CHAR UTF-8\n"
        "0 @I1@ INDI\n"
        "1 NAME Anna /Müller/\n"
        "1 SEX F\n"
        "1 BIRT\n"
        "2 DATE 1900\n"
        "1 DEAT\n"
        "2 DATE 1970\n"
        "0 @F1@ FAM\n"
        "1 HUSB @I1@\n"
        "1 WIFE @I2@\n"
        "1 CHIL @I3@\n"
        "0 TRLR\n"
    )


def test_export_individual_rows():
    parser = parse(_pedigree_text())
    rows = export_individual_rows(parser.get_root_element())
    assert len(rows) == 1
    row = rows[0]
    assert row["pointer"] == "@I1@"
    assert row["name"] == "Anna /Müller/"
    assert row["sex"] == "F"
    assert row["birth"] == "1900"
    assert row["death"] == "1970"


def test_export_json():
    parser = parse(_pedigree_text())
    text = export_json(export_individual_rows(parser.get_root_element()), [])
    data = json.loads(text)
    assert data["individuals"][0]["pointer"] == "@I1@"


def test_write_csv(tmp_path: Path):
    from gedwerk.core.export import write_csv

    path = tmp_path / "out.csv"
    rows = [["pointer", "name"], ["@I1@", "Test"]]
    write_csv(str(path), rows)
    assert path.exists()
    assert "pointer,name" in path.read_text(encoding="utf-8")


def test_export_json_empty():
    text = export_json([], [])
    data = json.loads(text)
    assert data["individuals"] == []
    assert data["families"] == []
