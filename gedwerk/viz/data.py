"""Data layer: read audit CSV + source GEDCOM, build the :class:`RenderPayload`.

Everything is a plain dataclass.  :func:`render` can be exercised against any
payload, including one built by tests (no GEDCOM required for rendering).
"""

from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from gedcom.parser import Parser

from ..analyze import collect_stats, validate
from ..anonymize.ageprior_extract import extract as _extract_priors
from ..core.ageprior import AgePrior, GateResult, gate, make_age_prior
from ..core.dates import extract_year
from ..core.io import decode_gedcom_bytes

if TYPE_CHECKING:
    from gedcom.element.element import Element


# Outcome keyword buckets derived from a ``est_note`` value.  ``gedwerk/anonymize/
# transforms/estimate.py`` writes the exact strings; a note is matched in this
# order (first hit wins).
_OUTCOME_ORDER: tuple[tuple[str, str], ...] = (
    ("written", "band "),
    ("below", "below min_confidence"),
    ("no_anchor", "no usable anchors"),
    ("coarse", "cohort"),
    ("best_guess", "live-year"),
)

# Canonical column order for the Confidence x Column matrix.
_COLUMN_ORDER: tuple[str, ...] = ("M", "P", "FS", "Grand", "Great")

# Anchor kind -> prior column.  The anchor's recorded relationship is used as a
# proxy for the prior's relationship column (the anchor's sex is not available
# at audit time, so "parent" / "aunt_uncle" / "spouse" / "marriage" all fall in
# the parent-generation column, ``P``).  ``M`` (female cohort) is **reserved**
# and stays 0 in v1 — see the prior module.
_KIND_TO_COLUMN: dict[str, str] = {
    "parent": "P",
    "child": "P",
    "census": "P",
    "baptism": "P",
    "eldest": "P",
    "sibling": "FS",
    "aunt_uncle": "P",
    "marriage": "P",
    "spouse": "P",
    "grandparent": "Grand",
    "grandchild": "Grand",
    "great-grandparent": "Great",
    "great-grandchild": "Great",
    "death": "P",
    "death_L1": "P",
    "death_L2": "P",
    "death_L3": "P",
    "burial": "P",
    "cohort": "P",
}


@dataclass
class PersonDerived:
    """One person's derived values (only safe-for-report fields)."""

    sex: str
    original_birth_year: int | None
    original_death_year: int | None
    est_decade: int | None
    est_confidence: str
    est_outcome: str | None
    est_anchor_kinds: tuple[str, ...]
    private: bool


@dataclass
class Kpis:
    """Scalar KPIs for the banner tile."""

    individuals: int = 0
    families: int = 0
    orphans: int = 0
    sex_m: int = 0
    sex_f: int = 0
    sex_other: int = 0
    birth_min: int | None = None
    birth_max: int | None = None
    birth_missing: int = 0
    est_count: int = 0
    total_missing_birth: int = 0
    privacy_yes: int = 0
    errors: int = 0
    warnings: int = 0


@dataclass(frozen=True)
class BirthBucket:
    """Per-year bucket counts. ``kind`` is ``"recorded"``/``"estimated"``/``"private"``."""

    year: int
    kind: str
    count: int


@dataclass(frozen=True)
class DeathBucket:
    """Deaths by year of death."""

    year: int
    count: int


@dataclass(frozen=True)
class EstimationOutcome:
    """One cell in the confidence x outcome grid."""

    confidence: str
    outcome: str
    count: int


@dataclass(frozen=True)
class ConfidenceColumnCell:
    """One cell of the confidence x prior-column matrix.

    ``column`` is a prior column name (``M`` / ``P`` / ``FS`` / ``Grand`` /
    ``Great``); ``M`` stays 0 in v1 (reserved).  A person with multiple anchor
    kinds in the same column is counted once per *distinct* column.
    """

    confidence: str
    column: str
    count: int


@dataclass(frozen=True)
class PriorColumnState:
    """A gate panel row for one prior column (M, P, FS, Grand, Great)."""

    name: str
    enabled: bool
    n: int
    lo: int | None
    hi: int | None
    centroid: int | None
    reason: str


@dataclass(frozen=True)
class PriorInfo:
    """Aggregated prior-gate panel."""

    enabled: bool
    reasons: str
    columns: tuple[PriorColumnState, ...] = ()


@dataclass(frozen=True)
class FindingCount:
    """Aggregate count for one validation code."""

    code: str
    severity: str
    count: int


@dataclass
class RenderPayload:
    """Full set of values the PDF renderer needs."""

    title: str
    kpis: Kpis
    birth_buckets: tuple[BirthBucket, ...] = ()
    death_buckets: tuple[DeathBucket, ...] = ()
    gap_histogram: tuple[tuple[int, int], ...] = ()
    outcomes: tuple[EstimationOutcome, ...] = ()
    confidence_column: tuple[ConfidenceColumnCell, ...] = ()
    prior: PriorInfo = field(default_factory=lambda: PriorInfo(enabled=False, reasons=""))
    findings: tuple[FindingCount, ...] = ()
    source_sha256: str = ""
    generated_utc: str = ""


# ---------------------------------------------------------------------------
# inputs
# ---------------------------------------------------------------------------


def read_source(path: Path, encoding: str = "auto") -> Element:
    """Parse the source GEDCOM file (strict).  Raises ``ValueError`` on failure.

    *encoding* follows :func:`gedwerk.core.io.decode_gedcom_bytes` (``"auto"``
    = UTF-8 with CP1252 fallback; ``"utf-8"`` / ``"cp1252"`` force the decode).
    """
    try:
        data = decode_gedcom_bytes(path.read_bytes(), encoding=encoding)
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"could not read {path} as GEDCOM ({encoding}): {exc}") from exc
    try:
        parser = Parser()
        parser.parse(data.splitlines(keepends=True), strict=True)
    except Exception as exc:  # noqa: BLE001 - the parser's exceptions are too varied to enumerate
        raise ValueError(f"could not parse {path} as GEDCOM: {exc}") from exc
    return parser.get_root_element()


def read_source_sha256(path: Path) -> str:
    """Hex SHA-256 of *path* (lowercase, full 64 chars)."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _year_of(value: str | None) -> int | None:
    """Return an int year for bucketing from a raw GEDCOM DATE value, or ``None``."""
    if not value:
        return None
    y = extract_year(value)
    return int(y) if y is not None else None


def _outcome_of(note: str) -> str | None:
    """Map a ``est_note`` string to its outcome bucket (first match wins)."""
    if not note:
        return None
    lowered = note.lower()
    for label, marker in _OUTCOME_ORDER:
        if marker.lower() in lowered:
            return label
    return None


# ---------------------------------------------------------------------------
# audit CSV
# ---------------------------------------------------------------------------


def load_audit_csv(path: Path) -> list[PersonDerived]:
    """Read the audit CSV into a list of :class:`PersonDerived`.

    Only fields the report needs are kept; ``pointer`` / ``name`` / ``final_name``
    are deliberately NOT retained (they contain personal data and are not used
    by the renderer).
    """
    out: list[PersonDerived] = []
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            sex_raw = (row.get("sex") or "").strip().upper()
            sex = sex_raw[:1] if sex_raw else ""
            birth = row.get("birth") or ""
            death = row.get("death") or ""
            est_raw = (row.get("estimated_birth") or "").strip()
            conf = (row.get("est_confidence") or "").strip().lower()
            note = (row.get("est_note") or "").strip()
            kinds_raw = (row.get("est_anchor_kinds") or "").strip()
            private = (row.get("private") or "").strip().lower() == "yes"
            est_decade = int(est_raw) if est_raw.isdigit() else None
            est_anchor_kinds = tuple(k.strip().lower() for k in kinds_raw.split(",") if k.strip())
            out.append(
                PersonDerived(
                    sex=sex,
                    original_birth_year=_year_of(birth),
                    original_death_year=_year_of(death),
                    est_decade=est_decade,
                    est_confidence=conf,
                    est_outcome=_outcome_of(note),
                    est_anchor_kinds=est_anchor_kinds,
                    private=private,
                )
            )
    return out


# ---------------------------------------------------------------------------
# prior / gate panel
# ---------------------------------------------------------------------------


def _build_prior_section(root: Element) -> PriorInfo:
    """Build the prior + gate panel by re-running the anonymize pipeline's math.

    Never raises.  On any failure returns a disabled :class:`PriorInfo` whose
    ``reasons`` string describes what happened.
    """
    records: dict[str, Element] = {}
    for c in root.get_child_elements():
        p = c.get_pointer()
        if p:
            records[p] = c
    try:
        pedigree, siblings, birth = _extract_priors(records)
        if not pedigree:
            return PriorInfo(enabled=False, reasons="no parent-offspring pairs in source")
        prior = make_age_prior(pedigree, siblings, birth)
    except (ValueError, ArithmeticError, IndexError, LookupError) as exc:
        return PriorInfo(enabled=False, reasons=str(exc))
    g: GateResult = gate(pedigree, siblings, birth, prior)
    return _prior_info_from_gate(prior, g)


def _prior_info_from_gate(prior: AgePrior, g: GateResult) -> PriorInfo:
    per_col = g.per_col
    states: list[PriorColumnState] = []
    for name in ("M", "P", "FS", "Grand", "Great"):
        try:
            n = prior.n_of(name)
        except KeyError:
            n = 0
        band = prior.band(name)
        centroid = prior.centroid(name)
        if name in per_col:
            enabled, reason_ = per_col[name]
            enabled = bool(enabled)
            reason = reason_ or ("" if enabled else "disabled by gate")
        else:
            enabled = False
            reason = "no prior"
        lo = band[0] if band is not None else None
        hi = band[1] if band is not None else None
        states.append(
            PriorColumnState(
                name=name,
                enabled=enabled,
                n=n,
                lo=lo,
                hi=hi,
                centroid=centroid,
                reason=reason,
            )
        )
    reasons = "; ".join(g.reasons) if not g.enabled else ""
    return PriorInfo(enabled=g.enabled, reasons=reasons, columns=tuple(states))


# ---------------------------------------------------------------------------
# findings
# ---------------------------------------------------------------------------


def _gap_histogram(root: Element) -> tuple[tuple[int, int], ...]:
    """Per-gap-year histogram of parent-child birth gaps (child_year - parent_year).

    Returns ``()``, or a tuple of ``(gap, count)`` sorted by gap.  Pairs where
    either party's year is missing are silently dropped.  Gaps > 80 are bucketed
    in ``80`` (the last bin).
    """
    records: dict[str, Element] = {}
    for c in root.get_child_elements():
        p = c.get_pointer()
        if p and c.get_tag() == "INDI":
            records[p] = c

    birth_year: dict[str, int] = {}
    for p, el in records.items():
        for child in el.get_child_elements():
            if child.get_tag() != "BIRT":
                continue
            for gc in child.get_child_elements():
                if gc.get_tag() == "DATE":
                    y = extract_year(gc.get_value() or "")
                    if y is not None:
                        birth_year[p] = int(y)
                    break

    bins: dict[int, int] = {}
    for p, el in records.items():
        cy = birth_year.get(p)
        if cy is None:
            continue
        for ref in el.get_child_elements():
            if ref.get_tag() != "FAMC":
                continue
            fam_str = (ref.get_value() or "").split()[0]
            fam_el = _find_fam(root, fam_str)
            if fam_el is None:
                continue
            for sp_ref in fam_el.get_child_elements():
                if sp_ref.get_tag() not in ("HUSB", "WIFE"):
                    continue
                sp = (sp_ref.get_value() or "").split()[0]
                py = birth_year.get(sp)
                if py is None or cy < py:
                    continue
                gap = min(cy - py, 80)
                bins[gap] = bins.get(gap, 0) + 1
    return tuple((gap, count) for gap, count in sorted(bins.items()))


def _find_fam(root: Element, fam_str: str) -> Element | None:
    """Find the top-level FAM record whose pointer matches *fam_str*."""
    for c in root.get_child_elements():
        if c.get_tag() == "FAM" and (c.get_pointer() or "") == fam_str:
            return c
    return None


def _finding_counts(report: object) -> tuple[FindingCount, ...]:
    """Aggregate one FindingCount per code (errors first, then code alpha)."""
    counts: dict[str, tuple[str, int]] = {}
    for severity in ("error", "warning"):
        issue_list: list[object]
        if severity == "error":
            issue_list = list(getattr(report, "errors", []) or [])
        else:
            issue_list = list(getattr(report, "warnings", []) or [])
        for i in issue_list:
            code = str(getattr(i, "code", ""))
            sev = str(getattr(i, "severity", severity))
            cur = counts.get(code, (sev, 0))
            counts[code] = (sev, cur[1] + 1)
    order = sorted(counts.items(), key=lambda kv: (kv[1][0] != "error", kv[0]))
    return tuple(FindingCount(code=code, severity=sev, count=count) for code, (sev, count) in order)


# ---------------------------------------------------------------------------
# grid + payload
# ---------------------------------------------------------------------------


def _outcome_grid(rows: list[PersonDerived]) -> tuple[EstimationOutcome, ...]:
    """Confidence x outcome grid, counting audit rows that reached a bucket.

    Every row contributes to exactly one cell (``(confidence, outcome)``); rows
    with no usable outcome are skipped.
    """
    cells: dict[tuple[str, str], int] = {}
    confs_seen: set[str] = set()
    for d in rows:
        if d.est_outcome is None:
            continue
        conf = d.est_confidence or "unknown"
        cells[(conf, d.est_outcome)] = cells.get((conf, d.est_outcome), 0) + 1
        confs_seen.add(conf)
    out: list[EstimationOutcome] = []
    for conf in sorted(confs_seen):
        for label, _marker in _OUTCOME_ORDER:
            n = cells.get((conf, label), 0)
            if n:
                out.append(EstimationOutcome(confidence=conf, outcome=label, count=n))
    return tuple(out)


def _confidence_column_grid(rows: list[PersonDerived]) -> tuple[ConfidenceColumnCell, ...]:
    """Confidence x prior-column matrix, counting one per (distinct column, conf).

    For each row that has at least one anchor kind, map each distinct
    :data:`_KIND_TO_COLUMN` target to a ``(confidence, column)`` cell and count
    once per target.  A row with parent+grandparent anchors contributes to both
    ``P`` and ``Grand`` (once each); a row with only parent anchors contributes
    to ``P`` once.
    """
    cells: dict[tuple[str, str], int] = {}
    for d in rows:
        if not d.est_anchor_kinds:
            continue
        conf = d.est_confidence or "unknown"
        targets: set[str] = set()
        for kind in d.est_anchor_kinds:
            col = _KIND_TO_COLUMN.get(kind)
            if col is not None:
                targets.add(col)
        for col in targets:
            cells[(conf, col)] = cells.get((conf, col), 0) + 1
    out: list[ConfidenceColumnCell] = []
    for conf in ("high", "medium", "low", "unknown"):
        for col in _COLUMN_ORDER:
            n = cells.get((conf, col), 0)
            if n:
                out.append(ConfidenceColumnCell(confidence=conf, column=col, count=n))
    return tuple(out)


def build_payload(
    *,
    source: Element,
    audit_rows: list[PersonDerived],
    title: str | None = None,
    source_sha256: str | None = None,
    now_utc: datetime | None = None,
) -> RenderPayload:
    """Aggregate audit-CSV rows + source GEDCOM into a single :class:`RenderPayload` (pure).

    ``source_sha256`` and ``now_utc`` are injectable for deterministic tests.
    """
    stats = collect_stats(source)
    report = validate(source)

    k = Kpis(
        individuals=stats.individuals,
        families=stats.families,
        orphans=stats.orphans,
        sex_m=int(stats.sex.get("M", 0) or 0),
        sex_f=int(stats.sex.get("F", 0) or 0),
        sex_other=int(stats.sex.get("U", 0) or 0)
        + int(stats.sex.get("X", 0) or 0)
        + int(stats.sex.get("other", 0) or 0),
        birth_missing=int(stats.birth_year.get("missing") or 0),
        errors=len(report.errors),
        warnings=len(report.warnings),
    )
    by_min = stats.birth_year.get("min")
    by_max = stats.birth_year.get("max")
    if isinstance(by_min, int):
        k.birth_min = by_min
    if isinstance(by_max, int):
        k.birth_max = by_max
    for d in audit_rows:
        if d.private:
            k.privacy_yes += 1
        if d.est_decade is not None:
            k.est_count += 1
        if d.original_birth_year is None:
            k.total_missing_birth += 1

    # Birth buckets (one row per (year, kind, count)).  ``private`` bucket uses
    # the recorded year when present, else the estimator's decade; if neither is
    # usable the person is dropped from the birth histogram (they still count
    # in the KPIs).
    bucket_map: dict[tuple[int, str], int] = {}
    for d in audit_rows:
        if d.private:
            year = d.original_birth_year if d.original_birth_year is not None else d.est_decade
            if year is None:
                continue
            key = (int(year), "private")
            bucket_map[key] = bucket_map.get(key, 0) + 1
        else:
            if d.original_birth_year is not None:
                key = (int(d.original_birth_year), "recorded")
            elif d.est_decade is not None:
                key = (int(d.est_decade), "estimated")
            else:
                continue
            bucket_map[key] = bucket_map.get(key, 0) + 1
    birth_buckets = tuple(
        BirthBucket(year=year, kind=kind, count=count)
        for (year, kind), count in sorted(bucket_map.items())
    )

    # Death buckets (year -> count).
    death_map: dict[int, int] = {}
    for d in audit_rows:
        y = d.original_death_year
        if y is None:
            continue
        death_map[int(y)] = death_map.get(int(y), 0) + 1
    death_buckets = tuple(
        DeathBucket(year=year, count=count) for year, count in sorted(death_map.items())
    )

    outcomes = _outcome_grid(audit_rows)
    confidence_column = _confidence_column_grid(audit_rows)
    prior = _build_prior_section(source)
    findings = _finding_counts(report)
    gaps = _gap_histogram(source)

    generated_utc = (now_utc or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    sha_short = (source_sha256 or "")[:16]
    return RenderPayload(
        title=title or "gedwerk visualization",
        kpis=k,
        birth_buckets=birth_buckets,
        death_buckets=death_buckets,
        gap_histogram=gaps,
        outcomes=outcomes,
        confidence_column=confidence_column,
        prior=prior,
        findings=findings,
        source_sha256=sha_short,
        generated_utc=generated_utc,
    )
