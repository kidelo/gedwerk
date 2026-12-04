"""Tests for ``gedwerk.analyze``.

Covers:
* ``collect_stats`` on the sample pedigree (exact counts, ranges);
* ``validate`` — clean file has no errors; synthetic files trigger the right
  codes;
* JSON structure of ``Stats.to_dict()`` and ``Report.to_dict()``.
"""

from __future__ import annotations

import json

from conftest import EXAMPLES, parse

from gedwerk.analyze.stats import collect_stats
from gedwerk.analyze.validate import validate

PEDIGREE = EXAMPLES / "pedigree.ged"


# ---------------------------------------------------------------------------
# stats: pedigree
# ---------------------------------------------------------------------------


def test_stats_pedigree_counts() -> None:
    root = parse(PEDIGREE.read_text()).get_root_element()
    s = collect_stats(root)
    assert s.individuals == 9
    assert s.families == 5
    assert s.sex["M"] == 5
    assert s.sex["F"] == 4
    assert s.sex["U"] == 0
    assert s.sex["X"] == 0
    assert s.sex["other"] == 0


def test_stats_pedigree_years() -> None:
    root = parse(PEDIGREE.read_text()).get_root_element()
    s = collect_stats(root)
    assert s.birth_year == {"min": 1900, "max": 1990, "missing": 0}
    assert s.death_year == {"min": 1980, "max": 1990, "missing": 6}


def test_stats_pedigree_misc() -> None:
    root = parse(PEDIGREE.read_text()).get_root_element()
    s = collect_stats(root)
    assert s.name_missing == 0
    assert s.orphans == 0
    assert s.birth_date_precision == {"full": 8, "approximate": 1, "partial": 0, "missing": 0}


def test_stats_to_dict_shape() -> None:
    root = parse(PEDIGREE.read_text()).get_root_element()
    d = collect_stats(root).to_dict()
    assert isinstance(d["individuals"], int)
    assert isinstance(d["families"], int)
    assert set(d["sex"].keys()) == {"M", "F", "U", "X", "other"}
    assert set(d["birth_year"].keys()) == {"min", "max", "missing"}
    assert set(d["death_year"].keys()) == {"min", "max", "missing"}
    assert set(d["birth_date_precision"].keys()) == {"full", "approximate", "partial", "missing"}


# ---------------------------------------------------------------------------
# validate: clean file
# ---------------------------------------------------------------------------


def test_validate_pedigree_no_errors() -> None:
    root = parse(PEDIGREE.read_text()).get_root_element()
    report = validate(root)
    assert not report.errors
    # The sample pedigree does have W_CHILD_BEFORE_PARENT warnings (I8 is the
    # son of I1/I2 with an earlier birth year), so the warning list may be
    # non-empty, but structural errors must be zero.
    assert all(i.code.startswith("W_") for i in report.warnings)


# ---------------------------------------------------------------------------
# validate: synthetic files
# ---------------------------------------------------------------------------


def _run(text: str):
    import io as _io

    from gedcom.parser import Parser

    p = Parser()
    p.parse(_io.BytesIO(text.encode("utf-8")), strict=False)
    root = p.get_root_element()
    return validate(root), collect_stats(root)


def _codes(report) -> set[str]:
    return {i.code for i in report.errors} | {i.code for i in report.warnings}


def test_validate_missing_head() -> None:
    text = "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1980\n0 TRLR\n"
    report, _ = _run(text)
    assert "E_MISS_HEAD" in _codes(report)


def test_validate_dangling_child() -> None:
    text = (
        "0 HEAD\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1980\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n1 CHIL @I99@\n"
        "0 TRLR\n"
    )
    report, _ = _run(text)
    assert "E_DANG_REF" in _codes(report)


def test_validate_death_before_birth() -> None:
    text = (
        "0 HEAD\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1990\n1 DEAT\n2 DATE 1950\n"
        "0 TRLR\n"
    )
    report, _ = _run(text)
    assert "E_DEAT_BEFORE_BIRT" in _codes(report)


def test_validate_duplicate_pointer() -> None:
    text = (
        "0 HEAD\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1980\n"
        "0 @I1@ INDI\n1 NAME Mary /Doe/\n1 BIRT\n2 DATE 1910\n1 DEAT\n2 DATE 1990\n"
        "0 TRLR\n"
    )
    report, _ = _run(text)
    assert "E_DUP_PTR" in _codes(report)


def test_validate_child_before_parent_warning() -> None:
    text = (
        "0 HEAD\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME Parent /P/\n1 BIRT\n2 DATE 1950\n"
        "0 @I2@ INDI\n1 NAME Child /C/\n1 BIRT\n2 DATE 1940\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n1 CHIL @I2@\n1 MARR\n2 DATE 1955\n"
        "0 TRLR\n"
    )
    report, _ = _run(text)
    assert "W_CHILD_BEFORE_PARENT" in _codes(report)
    assert "W_ASYM_LINK" in _codes(report)


def _fam_with_parent_child(parent_year: int, child_year: int) -> str:
    return (
        "0 HEAD\n1 CHAR UTF-8\n"
        f"0 @I1@ INDI\n1 NAME Parent /P/\n1 BIRT\n2 DATE {parent_year}\n"
        f"0 @I2@ INDI\n1 NAME Child /C/\n1 BIRT\n2 DATE {child_year}\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n1 CHIL @I2@\n"
        "0 TRLR\n"
    )


def test_validate_parent_age_normal_no_warning() -> None:
    # Parent born 1980, child born 2011 -> age at birth 31 (normal).
    report, _ = _run(_fam_with_parent_child(1980, 2011))
    assert "W_PARENT_TOO_YOUNG" not in _codes(report)
    assert "W_PARENT_TOO_OLD" not in _codes(report)
    assert "W_CHILD_BEFORE_PARENT" not in _codes(report)


def test_validate_parent_too_young() -> None:
    # Parent born 2000, child born 2011 -> age at birth 11 (< 12).
    report, _ = _run(_fam_with_parent_child(2000, 2011))
    assert "W_PARENT_TOO_YOUNG" in _codes(report)
    assert "W_PARENT_TOO_OLD" not in _codes(report)


def test_validate_parent_too_old() -> None:
    # Parent born 1900, child born 2011 -> age at birth 111 (> 80).
    report, _ = _run(_fam_with_parent_child(1900, 2011))
    assert "W_PARENT_TOO_OLD" in _codes(report)
    assert "W_PARENT_TOO_YOUNG" not in _codes(report)


def test_validate_bad_sex() -> None:
    text = (
        "0 HEAD\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 SEX Q\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1980\n"
        "0 TRLR\n"
    )
    report, _ = _run(text)
    assert "W_BAD_SEX" in _codes(report)


def test_validate_duplicate_head() -> None:
    text = (
        "0 HEAD\n1 CHAR UTF-8\n"
        "0 HEAD\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1980\n"
        "0 TRLR\n"
    )
    report, _ = _run(text)
    assert "E_DUP_HEAD" in _codes(report)
    assert "E_MISS_HEAD" not in _codes(report)


def test_validate_missing_trailer_warning() -> None:
    text = (
        "0 HEAD\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1980\n"
    )
    report, _ = _run(text)
    assert "W_MISSING_TRLR" in _codes(report)
    assert report.warnings and all(i.code.startswith("W_") for i in report.warnings)


def test_validate_missing_trailer_not_flagged_when_present() -> None:
    text = (
        "0 HEAD\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1980\n"
        "0 TRLR\n"
    )
    report, _ = _run(text)
    assert "W_MISSING_TRLR" not in _codes(report)


def test_validate_duplicate_living_indi_warning() -> None:
    text = (
        "0 HEAD\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1900\n"
        "0 @I2@ INDI\n1 NAME JOHN /DOE/\n1 BIRT\n2 DATE 1900\n"
        "0 TRLR\n"
    )
    report, _ = _run(text)
    assert "W_DUP_INDI" in _codes(report)


def test_validate_duplicate_indi_with_death_not_flagged() -> None:
    # A death record disambiguates same-name/birth-year people.
    text = (
        "0 HEAD\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1980\n"
        "0 @I2@ INDI\n1 NAME JOHN /DOE/\n1 BIRT\n2 DATE 1900\n"
        "0 TRLR\n"
    )
    report, _ = _run(text)
    assert "W_DUP_INDI" not in _codes(report)


def test_validate_different_birth_years_not_flagged() -> None:
    text = (
        "0 HEAD\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1900\n"
        "0 @I2@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1901\n"
        "0 TRLR\n"
    )
    report, _ = _run(text)
    assert "W_DUP_INDI" not in _codes(report)


def _plain_file() -> str:
    return (
        "0 HEAD\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME X /Y/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1980\n"
        "0 TRLR\n"
    )


def test_report_to_dict_shape() -> None:
    report, _ = _run(_plain_file())
    d = report.to_dict()
    assert isinstance(d["errors"], list)
    assert isinstance(d["warnings"], list)
    for i in d["errors"]:
        assert set(i.keys()) == {"code", "severity", "pointer", "message"}


def test_report_to_json() -> None:
    report, _ = _run(_plain_file())
    parsed = json.loads(report.to_json())
    assert "errors" in parsed and "warnings" in parsed
