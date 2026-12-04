"""Shared pytest fixtures and helpers."""

from __future__ import annotations

import io
from datetime import date
from pathlib import Path

import pytest
from gedcom.parser import Parser

from gedwerk.anonymize.pipeline import Anonymizer

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def parse(text: str) -> Parser:
    parser = Parser()
    parser.parse(io.BytesIO(text.encode("utf-8")), strict=False)
    return parser


def run(
    text: str,
    now: date = date(2020, 1, 1),
    uuid_suffix: bool = True,
    estimate_birth: bool = False,
    min_confidence: str = "low",
    report_path: Path | None = None,
    renumber_ids: bool = False,
    prior_mode: str = "auto",
    mode: str = "privacy",
    changes_only: bool = False,
) -> Parser:
    parser = parse(text)
    Anonymizer(
        now=now,
        uuid_suffix=uuid_suffix,
        estimate_birth=estimate_birth,
        min_confidence=min_confidence,
        report_path=report_path,
        renumber_ids=renumber_ids,
        prior_mode=prior_mode,
        mode=mode,
        changes_only=changes_only,
    ).anonymize(parser.get_root_element())
    return parser


def dump(parser: Parser) -> str:
    return parser.get_root_element().to_gedcom_string(recursive=True)


@pytest.fixture
def pedigree_text() -> str:
    return (EXAMPLES / "pedigree.ged").read_text(encoding="utf-8")
