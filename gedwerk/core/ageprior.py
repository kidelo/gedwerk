"""Age-difference prior matrix (pure math, no GEDCOM, no I/O).

Learns a distribution ``P(age_gap | relationship)`` over the five standard
relationship types (Mothers, Fathers, Full-sibs, Maternal half-sibs, Paternal
half-sibs), derives the two grand-generation columns by discrete convolution,
and gates the result so it is only used when the pedigree actually has enough
recorded birth years to make the learned distribution trustworthy.

This module composes *next to* the existing heuristic estimator (in
``gedwerk.core.lifespan`` for the death-year inversion, and in
``gedwerk.anonymize.transforms.estimate`` for the parent/child/sibling
banded anchors).  It does not replace them: the estimator consults the prior's
:meth:`AgePrior.band` / :meth:`AgePrior.centroid` /
:meth:`AgePrior.relative_likelihood` to *narrow* each anchor's band, *blend*
each anchor's point, and *rescale* each anchor's weight, with the heuristic
values as the guaranteed fallback when the prior is disabled or sparse (see
:func:`merge_band`, :func:`merge_point`, :func:`scale_weight`).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from .birthyear import Anchor

# ── Thresholds ─────────────────────────────────────────────────────────────
TINY: Final[float] = 0.001
"""Smallest probability kept after smoothing (below this a row is "impossible")."""
N_DATA: Final[int] = 20
"""Per-column minimum number of observed pairs before the learned distribution
is considered trustworthy."""
N_INDI_MIN: Final[int] = 20
"""Global gate: minimum individuals with a known birth year."""
N_PARENT_PAIRS_MIN: Final[int] = 30
"""Global gate: minimum complete (id, dam/sire) parent-offspring pairs."""
N_SIBLING_PAIRS_MIN: Final[int] = 10
"""Global gate: minimum complete full-sibling (FS) pairs with a known gap."""
MIN_BAND_WIDTH: Final[int] = 5
"""Minimum band width (years) for a column to be usable."""
DEFAULT_LAMBDA_NW: Final[float] = -math.log(0.5) / 100
"""Sequoia default: flatten weight W=0.5 at N=100."""


# ── Data classes ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class PedigreeRow:
    """One parent-offspring triple. ``dam``/``sire`` may be None."""

    id: str
    dam: str | None = None
    sire: str | None = None


@dataclass(frozen=True)
class SiblingGroup:
    """A group of full siblings sharing both parents (one family).

    Members within a single group are *full-siblings* of one another (in GEDCOM
    a family group is a single mother-father-child bundle).  Half-sibling
    relations (sharing one parent across two families) require the extractor
    to emit additional groups; this module treats each group's members as
    full-siblings of each other.
    """

    members: frozenset[str]
    dam: str | None = None
    sire: str | None = None


@dataclass(frozen=True)
class GateResult:
    """Gate outcome: whether the learned prior is usable, and why.

    ``enabled`` is True only when the global gate passes AND at least one
    per-column gate passes.  ``reasons`` is a tuple of human-readable
    explanations (empty when ``enabled`` is True); each reason is safe to log
    (counts only — no ids, no names).
    """

    enabled: bool
    reasons: tuple[str, ...]
    per_col: dict[str, tuple[bool, str]]


@dataclass(frozen=True)
class AgePrior:
    """A learned age-difference prior.

    Each column is a tuple indexed by age gap (in years); ``col[g]`` is the
    probability ``P(gap = g | relationship)`` (each column sums to 1 when
    non-empty).  The grand-generation columns are derived by discrete
    convolution of the combined ``M + P`` column.
    """

    M: tuple[float, ...]
    P: tuple[float, ...]
    FS: tuple[float, ...]
    MS: tuple[float, ...]
    PS: tuple[float, ...]
    Grand: tuple[float, ...]
    Great: tuple[float, ...]
    n: dict[str, int]
    max_age_parent: int
    discrete: bool = False

    def col(self, name: str) -> tuple[float, ...]:
        """One column by name (``M``, ``P``, ``FS``, ``MS``, ``PS``, ``Grand``, ``Great``).

        Raises:
            KeyError: if *name* is not a known column.
        """
        if name in ("M", "P", "FS", "MS", "PS", "Grand", "Great"):
            col: tuple[float, ...] = getattr(self, name)
            return col
        raise KeyError(name)

    def n_of(self, name: str) -> int:
        """Observed pair count for the column (0 when the column has no data)."""
        return self.n.get(name, 0)

    def relative_likelihood(self, name: str, gap: int) -> float:
        """``col[name][gap]`` — the probability mass at that gap (0.0 outside)."""
        c = self.col(name)
        if gap < 0 or gap >= len(c):
            return 0.0
        return c[gap]

    def band(self, name: str, q_lo: float = 0.05, q_hi: float = 0.95) -> tuple[int, int] | None:
        """A ``(lo, hi)`` year band covering the central mass of the column.

        Returns None when the column is empty.
        """
        c = self.col(name)
        if not c:
            return None
        nz = [(i, v) for i, v in enumerate(c) if v > TINY]
        if not nz:
            return None
        total = sum(v for _, v in nz)
        if total <= 0:
            return None
        lo, hi = nz[0][0], nz[-1][0]
        cum = 0.0
        target_lo = q_lo * total
        target_hi = q_hi * total
        for idx, v in nz:
            if cum < target_lo:
                lo = idx
            if cum >= target_hi:
                hi = idx
                break
            cum += v
        return (lo, hi)

    def centroid(self, name: str) -> int | None:
        """Probability-weighted centroid of the column (or None if degenerate)."""
        c = self.col(name)
        nz = [(i, v) for i, v in enumerate(c) if v > TINY]
        if not nz:
            return None
        total = sum(v for _, v in nz)
        if total <= 0:
            return None
        return int(round(sum(i * v for i, v in nz) / total))


@dataclass(frozen=True)
class DeathPrior:
    """A cohort-binned age-at-death prior (audit-supporting only)."""

    cohort_bins: tuple[int, ...]
    mean_age_at_death: tuple[float, ...]
    n: tuple[int, ...]


# ── Counting ──────────────────────────────────────────────────────────────────


def _count_columns(
    pedigree: Sequence[PedigreeRow],
    sibling_groups: Sequence[SiblingGroup],
    birth: Mapping[str, int],
) -> tuple[dict[str, list[int]], list[int], list[int]]:
    """Count the raw ``N[A, R]`` matrix over (age gap, relationship).

    Returns ``(cols, po_gaps, sib_gaps)``.  ``cols`` maps M/P/FS to a counts
    vector (indexed by gap, in years).  ``MS``/``PS`` are reserved (v2 will
    route true half-sibling observations here) and stay empty in v1, so the
    gate counts only real FS pairs.  All pairs with unknown birth years are
    skipped.
    """
    m_gaps: list[int] = []
    p_gaps: list[int] = []
    for row in pedigree:
        c = birth.get(row.id)
        if c is None:
            continue
        d = birth.get(row.dam) if row.dam else None
        s = birth.get(row.sire) if row.sire else None
        if d is not None and c >= d:
            m_gaps.append(c - d)
        if s is not None and c >= s:
            p_gaps.append(c - s)

    sib_gaps: list[int] = []
    for grp in sibling_groups:
        ms = sorted(birth[m] for m in grp.members if m in birth)
        if len(ms) < 2:
            continue
        for i in range(len(ms)):
            for j in range(i + 1, len(ms)):
                sib_gaps.append(abs(ms[j] - ms[i]))

    return (
        {"M": m_gaps, "P": p_gaps, "FS": sib_gaps, "MS": [], "PS": []},
        m_gaps + p_gaps,
        sib_gaps,
    )


def _to_counts_vector(gaps: list[int], width: int) -> list[int]:
    out = [0] * width
    for g in gaps:
        if 0 <= g < width:
            out[g] += 1
    return out


def _to_probability(vec: list[int]) -> list[float]:
    total = sum(vec)
    if total <= 0:
        return [0.0] * len(vec)
    return [c / total for c in vec]


def _flatten_blend(lr: list[float], flat: list[float], weight: float) -> list[float]:
    """``w * lr + (1 - w) * flat``."""
    return [weight * a + (1.0 - weight) * f for a, f in zip(lr, flat)]


def _flat_01(width: int, lo: int, hi: int) -> list[float]:
    """A flat 0/1 prior: 1 over ``[lo, hi]`` (inclusive), 0 elsewhere."""
    out = [0.0] * width
    for g in range(max(0, lo), min(width, hi + 1)):
        out[g] = 1.0
    return out


def _smooth(col: list[float]) -> list[float]:
    """Sequoia-style tail smoothing: fill pre-front and post-end with TINY,
    halve the row immediately past the last non-zero, and nudge rows that dip
    sharply below their neighbours up toward the neighbour mean (3 passes).
    """
    nz = [i for i, v in enumerate(col) if v > TINY]
    if not nz:
        return [0.0] * len(col)
    front, end = nz[0], nz[-1]
    out = list(col)
    for i in range(front):
        out[i] = TINY
    if end + 1 < len(out):
        out[end + 1] = col[end] / 2.0
    for i in range(end + 2, len(out)):
        out[i] = TINY
    for _ in range(3):
        for i in range(front + 1, len(out) - 1):
            nb = (out[i - 1] + out[i + 1]) / 2.0
            if out[i] > TINY and out[i] < 0.3 * nb:
                out[i] = round(0.8 * out[i] + 0.2 * nb, 6)
    return out


def _convolve(a: list[float], b: list[float]) -> list[float]:
    """Discrete convolution, re-normalised."""
    if not a or not b:
        return [0.0]
    sa, sb = sum(a), sum(b)
    if sa <= 0 or sb <= 0:
        return [0.0]
    out: list[float] = [0.0] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        if x == 0:
            continue
        for j, y in enumerate(b):
            if y == 0:
                continue
            out[i + j] += x * y
    total = sum(out)
    if total <= 0:
        return [0.0] * len(out)
    return [v / total for v in out]


def _normalize(vec: list[float]) -> list[float]:
    total = sum(vec)
    if total <= 0:
        return [0.0] * len(vec)
    return [v / total for v in vec]


def _reslice(vec: list[float], width: int) -> list[float]:
    if len(vec) == width:
        return vec
    if len(vec) < width:
        return vec + [0.0] * (width - len(vec))
    return vec[:width]


def make_age_prior(
    pedigree: Sequence[PedigreeRow],
    sibling_groups: Sequence[SiblingGroup],
    birth: Mapping[str, int],
    *,
    min_age_parent: int = 1,
    max_age_parent: int | None = None,
    discrete: bool | None = None,
    flatten: bool | None = None,
    lambda_nw: float = DEFAULT_LAMBDA_NW,
    smooth: bool = True,
) -> AgePrior:
    """Learn the age-difference prior from pedigree rows + sibling groups + birth years.

    The *width* of each column is ``max_age_parent + 2`` rows, indexed by age
    gap (years).  A column is the normalised probability
    ``P(gap | relationship)`` (sums to 1 when the relationship has at least
    one complete pair).

    `max_age_parent`: upper bound on parental age (defaults to the widest
    observed parent-offspring gap, clamped to at least 65).

    `discrete`: force discrete-generation mode (all PO gaps = 1).  Auto-detect
    when None: True only if every PO pair has gap 1, every sibling pair has
    gap 0, and n_M + n_P >= 20.

    `flatten`: blend sparse columns toward a flat 0/1 prior (default: True when
    n < ``N_DATA``, False otherwise; forced False when `discrete`).

    `lambda_nw`: flatten weight parameter (sequoia default = ``-log(0.5)/100``,
    yields W=0.5 at N=100).

    `smooth`: apply smoothing passes (default True; forced False when
    `discrete`).

    Raises:
        ValueError: if ``pedigree`` is empty, ``birth`` is empty, or there is
            no complete parent-offspring pair (at least one row where both the
            ``id`` and one of its parents are in ``birth``).
    """
    if not pedigree:
        raise ValueError("pedigree is empty")
    birth = dict(birth) if birth else {}
    if not birth:
        raise ValueError("no birth years supplied")

    cols, po_gaps, sib_gaps = _count_columns(pedigree, sibling_groups, birth)
    n_M, n_P = len(cols["M"]), len(cols["P"])
    if n_M + n_P == 0:
        raise ValueError(
            "no complete parent-offspring pair (need at least one row where both the "
            "offspring and its parent have a known birth year in `birth`)"
        )

    all_gaps = [*po_gaps, *sib_gaps]
    max_observed = max(all_gaps, default=0)

    if max_age_parent is None:
        max_age_parent = max(max_observed + 2, 70, min_age_parent + 1)
    width = max_age_parent + 2
    width = max(width, max_observed + 2)

    if discrete is None:
        all_po_gap_1 = all(g == 1 for g in po_gaps) if po_gaps else False
        all_sib_gap_0 = all(g == 0 for g in sib_gaps) if sib_gaps else True
        discrete = bool(
            all_po_gap_1 and all_sib_gap_0 and (n_M + n_P) >= 20 and len(sib_gaps) >= 20
        )

    def _flat_for(gaps_list: list[int]) -> list[float]:
        if not gaps_list:
            return _normalize(_flat_01(width, min_age_parent, max_age_parent))
        lo = min(min(gaps_list), min_age_parent)
        hi = max(max(gaps_list), max_age_parent)
        return _normalize(_flat_01(width, lo, hi))

    def _learn(gaps_list: list[int], n: int) -> list[float]:
        if n == 0:
            return _normalize(_flat_01(width, min_age_parent, max_age_parent))
        vec = _to_counts_vector(gaps_list, width)
        pa = _to_probability(vec)
        use_flatten = (n < N_DATA) if flatten is None else flatten
        if use_flatten and not discrete:
            w = 1.0 - math.exp(-lambda_nw * n)
            flat = _flat_for(gaps_list)
            lr = _flatten_blend(pa, flat, w)
        else:
            lr = list(pa)
        if smooth and not discrete:
            lr = _smooth(lr)
        lr = _reslice(lr, width)
        return _normalize(lr)

    M = _learn(cols["M"], n_M)
    P = _learn(cols["P"], n_P)
    FS = _learn(cols["FS"], len(cols["FS"]))
    # MS / PS carry no observed pairs in v1 (the extractor only emits
    # full-sibling groups); they are reserved for a v2 half-sibling split.
    MS: tuple[float, ...] = ()
    PS: tuple[float, ...] = ()

    combined = [a * 0.5 + b * 0.5 for a, b in zip(M, P)]
    # Grand = parent-of-parent: sum of two parent gaps (M+P combined, convolved).
    # Great = grandparent-of-parent-of-parent: three summed gaps.
    # Neither is truncated to the PO width — the convolution extends the support.
    Grand = _normalize(_convolve(combined, combined))
    Great = _normalize(_convolve(combined, Grand))
    if smooth and not discrete:
        Grand = _smooth(Grand)
        Great = _smooth(Great)
    Grand = _normalize(Grand)
    Great = _normalize(Great)

    return AgePrior(
        M=tuple(M),
        P=tuple(P),
        FS=tuple(FS),
        MS=tuple(MS),
        PS=tuple(PS),
        Grand=tuple(Grand),
        Great=tuple(Great),
        n={
            "M": n_M,
            "P": n_P,
            "FS": len(cols["FS"]),
            # MS / PS are reserved for v2 half-sibling observations; v1 emits
            # no such pairs, so their counts stay 0 (never the FS count).
            "MS": 0,
            "PS": 0,
            # Grand / Great are derived columns (convolutions of M + P).  Their
            # effective sample size is the sum of their sources; this is what
            # `gate` and `refine_anchor` use to check "dense enough" for the
            # derived columns without requiring direct grand data.
            "Grand": n_M + n_P,
            "Great": n_M + n_P,
        },
        max_age_parent=max_age_parent,
        discrete=discrete,
    )


def gate(
    pedigree: Sequence[PedigreeRow],
    sibling_groups: Sequence[SiblingGroup],
    birth: Mapping[str, int],
    prior: AgePrior | None,
    *,
    n_indi_min: int = N_INDI_MIN,
    n_parent_pairs_min: int = N_PARENT_PAIRS_MIN,
    n_sibling_pairs_min: int = N_SIBLING_PAIRS_MIN,
    n_col_min: int = N_DATA,
    min_band_width: int = MIN_BAND_WIDTH,
) -> GateResult:
    """Global + per-column usability gate.

    Global (all must hold):
      - number of individuals in ``birth`` >= ``n_indi_min``
      - ``n["M"] + n["P"]`` (complete PO pairs) >= ``n_parent_pairs_min``
      - ``n["FS"]`` (complete full-sibling pairs) >= ``n_sibling_pairs_min``
    Per-column (each of M, P, FS is evaluated independently; Grand and
    Great are always marked enabled when the PO columns are enabled, since they
    are convolutions of the PO columns):
      - ``n[col]`` (for M/P/FS) >= ``n_col_min``
      - ``band(col)`` width >= ``min_band_width``
      - column is non-degenerate (not all-zero, and at least two distinct
        non-zero values)
    """
    reasons: list[str] = []
    n_indi_in_birth = len(birth)
    if n_indi_in_birth < n_indi_min:
        reasons.append(f"INDI with birth year {n_indi_in_birth} < {n_indi_min}")

    n_po: int = 0
    n_sib: int = 0
    if prior is not None:
        n_po = prior.n_of("M") + prior.n_of("P")
        n_sib = prior.n_of("FS")
    if n_po < n_parent_pairs_min:
        reasons.append(f"parent pairs {n_po} < {n_parent_pairs_min}")
    if n_sib < n_sibling_pairs_min:
        reasons.append(f"sibling pairs {n_sib} < {n_sibling_pairs_min}")

    per_col: dict[str, tuple[bool, str]] = {}
    if prior is None:
        for name in ("M", "P", "FS", "Grand", "Great"):
            per_col[name] = (False, "no prior")
    else:
        direct: dict[str, bool] = {}
        for name in ("M", "P", "FS"):
            n = prior.n_of(name)
            if n < n_col_min:
                per_col[name] = (False, f"n={n} < {n_col_min}")
                direct[name] = False
                continue
            band = prior.band(name)
            if band is None:
                per_col[name] = (False, "no usable band")
                direct[name] = False
                continue
            if band[1] - band[0] < min_band_width:
                per_col[name] = (False, f"band width {band[1] - band[0]} < {min_band_width}")
                direct[name] = False
                continue
            col = prior.col(name)
            nz = [v for v in col if v > TINY]
            if not nz or len(set(round(v, 4) for v in nz)) <= 1:
                per_col[name] = (False, "degenerate column")
                direct[name] = False
                continue
            per_col[name] = (True, "")
            direct[name] = True
        if direct.get("M") or direct.get("P"):
            per_col["Grand"] = (True, "")
            per_col["Great"] = (True, "")
        else:
            per_col["Grand"] = (False, "requires at least one of M/P")
            per_col["Great"] = (False, "requires Grand")

    enabled = (not reasons) and any(ok for ok, _ in per_col.values())
    return GateResult(
        enabled=enabled,
        reasons=tuple(reasons),
        per_col=per_col,
    )


def merge_band(
    old: tuple[int, int],
    data: tuple[int, int] | None,
    n: int,
    *,
    min_overlap: int = MIN_BAND_WIDTH,
    n_data: int = N_DATA,
) -> tuple[int, int]:
    """Merge a heuristic band with a learned band.

    - ``data is None`` → return ``old`` unchanged.
    - ``n >= n_data`` → return ``data`` (we trust the data).
    - Otherwise: use the intersection ``lo = max(old.lo, data.lo)`` and
      ``hi = min(old.hi, data.hi)`` when it is at least ``min_overlap`` wide;
      else return ``old``.
    """
    if data is None:
        return old
    if n >= n_data:
        return data
    lo = max(old[0], data[0])
    hi = min(old[1], data[1])
    if hi - lo >= min_overlap:
        return (lo, hi)
    return old


def merge_point(
    old: int,
    data: int | None,
    n: int,
    *,
    n_data: int = N_DATA,
) -> int:
    """Blend a heuristic centroid with a learned centroid.

    ``w_data = n / (n + n_data)`` → 0.5 at n=20, → 1.0 as n grows.
    """
    if data is None:
        return old
    w_data = n / (n + n_data)
    return int(round(w_data * data + (1.0 - w_data) * old))


def scale_weight(
    old_w: float,
    relative_likelihood: float,
    col_width: int,
) -> float:
    """Scale an anchor's weight by a likelihood ratio relative to the column's
    uniform baseline.

    The reference prior is ``1 / col_width`` (uniform over the column's
    support).  ``ratio = max(0.0, relative_likelihood / (1/col_width))`` is
    clamped to ``[0.25, 3.0]`` so the learned prior can only *moderately*
    rescale the anchor — never remove it, never amplify a spurious one past
    3x.  Passing ``col_width`` as 0 returns ``old_w`` unchanged (safe
    fallback).
    """
    if col_width <= 0:
        return old_w
    ratio = max(0.0, relative_likelihood) / (1.0 / col_width)
    factor = max(0.25, min(3.0, ratio))
    return old_w * factor


def refine_anchor(
    anchor: Anchor,
    prior: AgePrior,
    col: str,
    *,
    n_col_min: int = N_DATA,
    min_band_width: int = MIN_BAND_WIDTH,
) -> Anchor:
    """Blend an :class:`~gedwerk.core.birthyear.Anchor` with the prior's column
    *col*, returning a new refined :class:`Anchor`.

    Anchor semantics:

    - ``anchor.year`` is the anchor person's birth (recorded) year.
    - ``anchor.low`` / ``anchor.high`` are the *focal's* birth-year bounds.
    - ``anchor.point`` is the focal's soft best-guess year.

    The prior's column is indexed by the *generation gap*
    ``|child_birt − parent_birt|`` (positive years).  This function:

    1. Detects whether the anchor's band is **one-sided** (focal is strictly
       older or younger than the anchor — parent / child / grand anchors) or
       **symmetric** (focal could be on either side of the anchor — sibling
       anchors).
    2. Converts the anchor's ``(low, high)`` to a *gap range*
       ``(old_lo_gap, old_hi_gap)``.
    3. Merges the gap range with ``prior.band(col)`` (never *wider* than old).
    4. Blends the gap point with ``prior.centroid(col)``.
    5. Scales the weight by ``prior.relative_likelihood(col, old_gap_point)``
       (clamped ``[0.25, 3.0]``).
    6. Maps the merged gap back to focal's birth-year space on the correct
       side of ``anchor.year``.

    The anchor is returned unchanged if:

    - *col* is not in the prior (unknown relationship — returns *anchor* as-is);
    - the column's observed pair count is below ``n_col_min`` (sparse data);
    - the column has no usable band (empty or degenerate);
    - the merged band would *widen* beyond the old band (the prior only narrows).

    The new anchor never widens the band and never changes ``kind`` or
    ``year``; only ``low``, ``high``, ``point`` and ``weight`` change.
    """
    try:
        n = prior.n_of(col)
    except KeyError:
        return anchor
    if n < n_col_min:
        return anchor
    data_band = prior.band(col)
    if data_band is None:
        return anchor
    if data_band[1] - data_band[0] < min_band_width:
        return anchor

    lo_rel = anchor.low - anchor.year
    hi_rel = anchor.high - anchor.year

    if lo_rel <= 0 <= hi_rel:
        # Symmetric (sibling-like): focal is on both sides of the anchor.
        symmetric = True
        side_sign = 1
        old_gap_lo = 0
        old_gap_hi = max(abs(lo_rel), abs(hi_rel))
    else:
        # One-sided (generation anchor): focal is strictly older or younger.
        symmetric = False
        side_sign = 1 if lo_rel > 0 else -1
        old_gap_lo = min(abs(lo_rel), abs(hi_rel))
        old_gap_hi = max(abs(lo_rel), abs(hi_rel))

    old = (old_gap_lo, old_gap_hi)
    old_width = old_gap_hi - old_gap_lo

    merged = merge_band(old, data_band, n, min_overlap=min_band_width)
    new_width = merged[1] - merged[0]
    if new_width > old_width:
        merged = old
        new_width = old_width

    old_point_gap = abs(anchor.point - anchor.year)
    centroid = prior.centroid(col)
    new_point_gap = old_point_gap
    if centroid is not None:
        new_point_gap = merge_point(old_point_gap, centroid, n)
        new_point_gap = max(merged[0], min(merged[1], new_point_gap))

    if symmetric:
        new_low = anchor.year - merged[1]
        new_high = anchor.year + merged[1]
        # For a symmetric anchor the prior's column centroid represents the
        # *mean* age spread within a sibling group, not a "focal offset from
        # the anchor".  The heuristic point (typically the anchor person's own
        # year, i.e. gap 0 relative to the focal) is a better estimate of the
        # focal than the prior's mean-spread point, so we keep the original
        # point and only use the prior to narrow the *band*.
        new_point = anchor.point
    else:
        new_low = anchor.year + side_sign * merged[0]
        new_high = anchor.year + side_sign * merged[1]
        new_point = anchor.year + side_sign * new_point_gap

    if new_low > new_high:
        new_low, new_high = new_high, new_low
    new_point = max(new_low, min(new_high, new_point))
    # The band is mapped from the prior's *gap* support (anchor.year ± gaps);
    # for an asymmetric old band (gap support != focal span) the gap-overlap
    # guard above only bounded the point, not the real ± width.  Clamp the
    # focal band to the original one so refine never widens it.
    new_low = max(new_low, anchor.low)
    new_high = min(new_high, anchor.high)

    # Likelihood ratio relative to the column's uniform baseline: how much
    # more likely the prior makes the anchor's gap than a flat column would.
    nz_count = sum(1 for v in prior.col(col) if v > TINY)
    mass = prior.relative_likelihood(col, old_point_gap)
    new_weight = scale_weight(anchor.weight, mass, max(1, nz_count))

    return replace(anchor, low=new_low, high=new_high, point=new_point, weight=new_weight)


def make_death_prior(
    pairs: Sequence[tuple[int, int]],
    *,
    cohort: int = 10,
    n_min_per_bin: int = N_DATA,
    n_min_total: int = 30,
) -> DeathPrior | None:
    """A cohort-binned age-at-death prior (audit-supporting only).

    Returns None when the data are too sparse (global < ``n_min_total``, or
    every bin has fewer than ``n_min_per_bin`` pairs).  Otherwise ``n``,
    ``cohort_bins`` and ``mean_age_at_death`` have one entry per cohort bin
    (the representative year, typically ``bin * cohort + cohort // 2``).
    """
    if len(pairs) < n_min_total:
        return None
    by_bin: dict[int, list[int]] = {}
    for birth_y, death_y in pairs:
        if death_y <= birth_y:
            continue
        bin_key = (int(birth_y) // cohort) * cohort + cohort // 2
        by_bin.setdefault(bin_key, []).append(death_y - birth_y)
    if not by_bin:
        return None
    if all(len(v) < n_min_per_bin for v in by_bin.values()):
        return None
    bins = tuple(sorted(by_bin))
    mean_age = tuple(round(sum(by_bin[b]) / len(by_bin[b]), 2) for b in bins)
    ns = tuple(len(by_bin[b]) for b in bins)
    return DeathPrior(cohort_bins=bins, mean_age_at_death=mean_age, n=ns)
