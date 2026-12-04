"""Tests for the ``gedwerk.viz`` data layer (audit CSV → :class:`RenderPayload`)."""

from __future__ import annotations

import hashlib
from pathlib import Path

from conftest import EXAMPLES, parse, run

from gedwerk.viz import (
    build_payload,
    load_audit_csv,
    read_source,
    read_source_sha256,
)

PEDIGREE = EXAMPLES / "pedigree.ged"


def _write_report(tmp_path: Path) -> Path:
    out = tmp_path / "audit.csv"
    run(PEDIGREE.read_text(encoding="utf-8"), report_path=out, estimate_birth=True)
    return out


def test_read_source_sha256_matches_hashlib() -> None:
    data = PEDIGREE.read_bytes()
    expected = hashlib.sha256(data).hexdigest()
    assert read_source_sha256(PEDIGREE) == expected
    assert len(expected) == 64


def test_read_source_returns_element_with_pointer_children() -> None:
    root = read_source(PEDIGREE)
    assert root.get_pointer() == ""
    indi = [c for c in root.get_child_elements() if c.get_tag() == "INDI"]
    assert len(indi) == 9


def test_load_audit_csv_parses_rows(tmp_path: Path) -> None:
    audit = _write_report(tmp_path)
    rows = load_audit_csv(audit)
    assert len(rows) == 9
    first = rows[0]
    assert first.sex in {"M", "F", ""}
    assert first.original_birth_year == 1927
    assert first.original_death_year == 1985
    assert first.private is False


def test_load_audit_csv_private_and_decade(tmp_path: Path) -> None:
    audit = _write_report(tmp_path)
    rows = load_audit_csv(audit)
    private = [r for r in rows if r.private]
    assert private, "expected at least one private person in the pedigree report"


def test_load_audit_csv_captures_estimate(tmp_path: Path) -> None:
    """A child missing BIRT gets an estimated decade when run with --estimate-birth."""
    out = tmp_path / "audit.csv"
    text = (
        "0 @M@ INDI\n1 NAME Mom\n1 SEX F\n1 BIRT\n2 DATE 1900\n"
        "0 @T@ INDI\n1 NAME Kid\n1 SEX M\n"
        "0 @F1@ FAM\n1 WIFE @M@\n1 CHIL @T@\n"
        "0 TRLR\n"
    )
    run(text, report_path=out, estimate_birth=True)
    rows = load_audit_csv(out)
    est = [r for r in rows if r.est_decade is not None]
    assert est, "expected at least one row with an estimated decade"
    assert est[0].est_confidence in {"low", "medium", "high", "coarse"}


def test_load_audit_csv_no_anchor_note_bucketed(tmp_path: Path) -> None:
    """An isolated individual with no usable anchors lands in the ``no_anchor``
    bucket."""
    out = tmp_path / "audit.csv"
    text = "0 @Lonely@ INDI\n1 NAME Lonely\n1 SEX F\n0 TRLR\n"
    run(text, report_path=out, estimate_birth=True)
    rows = load_audit_csv(out)
    lone = rows[0]
    assert lone.est_outcome == "no_anchor"


def test_build_payload_kpis_and_buckets(tmp_path: Path) -> None:
    audit = _write_report(tmp_path)
    rows = load_audit_csv(audit)
    payload = build_payload(
        source=read_source(PEDIGREE),
        audit_rows=rows,
        title="t",
        source_sha256="ab" * 32,
        now_utc=None,
    )
    assert payload.kpis.individuals == 9
    assert payload.kpis.families == 5
    assert payload.kpis.sex_m > 0
    assert payload.kpis.sex_f > 0
    assert payload.kpis.birth_min is not None
    assert payload.kpis.birth_max is not None
    assert payload.kpis.privacy_yes > 0
    total_birth = sum(b.count for b in payload.birth_buckets)
    assert total_birth > 0
    kinds = {b.kind for b in payload.birth_buckets}
    assert "recorded" in kinds and "private" in kinds


def test_build_payload_outcomes_grid_buckets(tmp_path: Path) -> None:
    """A tree that triggers estimation populates the outcomes grid with valid cells."""
    out = tmp_path / "audit.csv"
    text = (
        "0 @M@ INDI\n1 NAME Mom\n1 SEX F\n1 BIRT\n2 DATE 1900\n"
        "0 @T@ INDI\n1 NAME Kid\n1 SEX M\n"
        "0 @F1@ FAM\n1 WIFE @M@\n1 CHIL @T@\n"
        "0 TRLR\n"
    )
    run(text, report_path=out, estimate_birth=True)
    rows = load_audit_csv(out)
    payload = build_payload(source=parse(text).get_root_element(), audit_rows=rows)
    total = sum(o.count for o in payload.outcomes)
    assert total > 0
    for o in payload.outcomes:
        assert o.confidence in {"low", "medium", "high", "unknown"}
        assert o.outcome in {"written", "below", "no_anchor", "coarse", "best_guess"}
        assert o.count > 0


def test_build_payload_confidence_column_maps_parents_to_P(tmp_path: Path) -> None:
    """``parent`` anchors land in the ``P`` column of the confidence matrix."""
    out = tmp_path / "audit.csv"
    text = (
        "0 @M@ INDI\n1 NAME Mom\n1 SEX F\n1 BIRT\n2 DATE 1900\n"
        "0 @T@ INDI\n1 NAME Kid\n1 SEX M\n"
        "0 @F1@ FAM\n1 WIFE @M@\n1 CHIL @T@\n0 TRLR\n"
    )
    run(text, report_path=out, estimate_birth=True)
    rows = load_audit_csv(out)
    payload = build_payload(source=parse(text).get_root_element(), audit_rows=rows)
    cells = {(c.confidence, c.column): c.count for c in payload.confidence_column}
    some = [r for r in rows if r.est_anchor_kinds]
    assert some, "expected at least one estimated person with anchor kinds"
    r = some[0]
    conf = r.est_confidence or "unknown"
    assert cells.get((conf, "P"), 0) >= 1


def test_confidence_column_grid_counts_distinct_columns_once() -> None:
    """One person with parent+grandparent anchors counts in P and Grand, once each."""
    from gedwerk.viz.data import PersonDerived, _confidence_column_grid

    p1 = PersonDerived(
        sex="M",
        original_birth_year=None,
        original_death_year=None,
        est_decade=1920,
        est_confidence="medium",
        est_outcome="written",
        est_anchor_kinds=("parent", "parent", "grandparent"),
        private=False,
    )
    p2 = PersonDerived(
        sex="M",
        original_birth_year=None,
        original_death_year=None,
        est_decade=None,
        est_confidence="",
        est_outcome=None,
        est_anchor_kinds=(),
        private=True,
    )
    cells = {(c.confidence, c.column): c.count for c in _confidence_column_grid([p1, p2])}
    assert cells[("medium", "P")] == 1
    assert cells[("medium", "Grand")] == 1
    assert ("medium", "M") not in cells


def test_build_payload_prior_is_well_formed(tmp_path: Path) -> None:
    audit = _write_report(tmp_path)
    rows = load_audit_csv(audit)
    payload = build_payload(source=read_source(PEDIGREE), audit_rows=rows)
    names = {c.name for c in payload.prior.columns}
    assert names == {"M", "P", "FS", "Grand", "Great"}


def test_build_payload_findings_well_formed(tmp_path: Path) -> None:
    audit = _write_report(tmp_path)
    rows = load_audit_csv(audit)
    payload = build_payload(source=read_source(PEDIGREE), audit_rows=rows)
    for f in payload.findings:
        assert f.severity in {"error", "warning"}
        assert f.count > 0
        assert f.code


def test_build_payload_deterministic_timestamp(tmp_path: Path) -> None:
    from datetime import datetime, timezone

    audit = _write_report(tmp_path)
    rows = load_audit_csv(audit)
    fixed = datetime(2020, 1, 1, tzinfo=timezone.utc)
    p = build_payload(source=read_source(PEDIGREE), audit_rows=rows, now_utc=fixed)
    assert p.generated_utc == "2020-01-01T00:00:00Z"
