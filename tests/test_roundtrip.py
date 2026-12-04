"""GEDCOM round-trip tests through python-gedcom."""

from __future__ import annotations

import io
from datetime import date

import pytest
from conftest import run
from gedcom.parser import Parser


def _anonymized_with(now, text: str) -> Parser:
    return run(text, now=now)


def _dump(parser: Parser) -> str:
    return parser.get_root_element().to_gedcom_string(recursive=True)


@pytest.fixture
def ref_date() -> date:
    return date(2020, 1, 1)


def test_roundtrip_reparses_without_error(ref_date, pedigree_text: str) -> None:
    text = _dump(_anonymized_with(ref_date, pedigree_text))
    reparsed = Parser()
    reparsed.parse(io.BytesIO(text.encode("utf-8")), strict=True)
    assert reparsed.get_root_element().to_gedcom_string(recursive=True) == text


def test_trivial_roundtrip_no_churn(ref_date) -> None:
    text = "0 @I1@ INDI\n1 NAME Old /Guy/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1970\n0 TRLR\n"
    assert "@I1@" in _dump(_anonymized_with(ref_date, text))


def test_no_original_names_anywhere(ref_date, pedigree_text: str) -> None:
    out = _dump(_anonymized_with(ref_date, pedigree_text))
    # Anonymized living individuals must have their names gone.
    for name in ["Robert James", "Susan Kay", "Emily Jane", "Thomas", "Anna"]:
        assert name not in out
    assert "R.J.S." in out
    assert "S.K.S." in out
    # Deceased people born before the cutoff keep their real names.
    assert "John Michael" in out


def test_pedigree_roundtrip_idempotent(ref_date, pedigree_text: str) -> None:
    first = _dump(_anonymized_with(ref_date, pedigree_text))
    second = _dump(_anonymized_with(ref_date, first))
    assert first == second


def test_estimate_roundtrip_reparses(ref_date) -> None:
    text = (
        "0 @M@ INDI\n1 NAME M /X/\n1 SEX F\n1 BIRT\n2 DATE 1880\n1 DEAT\n2 DATE 1950\n"
        "0 @T@ INDI\n1 NAME T /X/\n1 DEAT\n2 DATE 1960\n"
        "0 @S@ INDI\n1 NAME S /X/\n1 BIRT\n2 DATE 1910\n1 DEAT\n2 DATE 1980\n"
        "0 @F1@ FAM\n1 WIFE @M@\n1 CHIL @T@\n1 CHIL @S@\n0 TRLR\n"
    )
    first = _dump(run(text, now=ref_date, estimate_birth=True))
    assert "ABT" in first
    # Re-parse the output and run again: the BIRT line is not duplicated.
    second = _dump(run(first, now=ref_date, estimate_birth=True))
    assert first == second
    # exactly one BIRT block on the estimated individual
    t_blob = first.split("@T@")[1].split("0 @S@")[0]
    assert t_blob.count("BIRT") == 1


def test_private_name_is_idempotent_under_reestimation(ref_date) -> None:
    # A recent private person whose recorded birth is stripped in pass 1 gets
    # re-estimated from kin in pass 2.  The anonymized name must be *stable*:
    # re-deriving initials must not fold the pointer's letters in
    # (previously ``U.[@T@]`` drifted to ``U.T.[@T@]``).
    text = (
        "0 @P@ INDI\n1 NAME Pa /R/\n1 SEX M\n1 BIRT\n2 DATE 1920\n1 DEAT\n2 DATE 2000\n"
        "0 @T@ INDI\n1 NAME U /X/\n1 SEX M\n1 BIRT\n2 DATE 1955\n1 FAMC @F@\n"
        "0 @F@ FAM\n1 HUSB @P@\n1 CHIL @T@\n0 TRLR\n"
    )
    first = _dump(run(text, now=ref_date, estimate_birth=True))
    # T is recent -> private.  The name is clean (pointer NOT in the NAME — it
    # rides on a REFN line), and re-deriving stays stable across runs.
    assert "U.X." in first
    assert "1 REFN T" in first
    assert "[@T@]" not in first
    second = _dump(run(first, now=ref_date, estimate_birth=True))
    assert first == second
