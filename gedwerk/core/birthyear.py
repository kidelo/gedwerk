"""Pure birth-year estimation math (no GEDCOM, no I/O).

Given a focal individual and a list of *recorded* (never estimated) :class:`Anchor`
objects, this module narrows a plausible birth-year range, derives a best point
estimate, and snaps it to a decade (10-year bucket).  It returns a confidence
grade so the caller can skip weak guesses.

Anchor kinds & scores
---------------------
Each anchor kind carries a *score* (see ``_SCORES`` below) representing how
much that anchor alone narrows the estimate on the focal individual.  Scores
are **summed** over all anchors.  Direct logical constraints (parent's or
child's birth year) and recorded age-at-census are the strongest; each extra
generation away lowers the score.  Heuristic priors (spouse, sibling, aunt/
uncle, marriage year) score lower still.  Recorded *death* years for a
person or relative whose birth is missing score just below the equal-level
birth anchors (they go through the estimated lifespan prior).

Confidence tiers
----------------
The total score and the width of the resulting band decide the tier:

* **high**   — score >= 5.0 AND band <= 20 years
               (e.g. a parent + a child, or parent + census agreeing);
* **medium** — score >= 2.0 AND band <= 40 years
               (a single parent/child/census, or two weak heuristics);
* **low**    — score >= 1.0 AND band <= 50 years
                (e.g. a single sibling, spouse, or death-year anchor).

A single **recorded death year** (focal person, or a dead relative whose birth
is missing) inverts to a birth bound via the era/sex-aware lifespan prior in
:mod:`gedwerk.core.lifespan` and scores 2.0-2.5, so a dead person whose birth
is missing can still reach a (medium) estimate from their own death alone.

Refusal to guess
----------------
The function returns ``None`` (i.e. *no estimate*) when:

* the anchor list is empty;
* after progressively dropping the weakest anchors the survivors still
  disagree (lo > hi) or span more than 50 years;
* the total score of the survivors is below 1.0 (e.g. a single
  great-grandparent, great-grandchild, aunt, or death-year anchor on its own
  scores 0.5 each - below the threshold).

A wide, contradictory "low-confidence" estimate is a *worse* outcome than no
estimate at all: it looks plausible but could easily be decades off.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Anchor:
    """A single dated anchor contributing to the estimate.

    :param kind: which relationship / event the anchor is (see module docstring
        for the full list of kinds and their scores).
    :param year: the *recorded* year the anchor is based on.
    :param low: a hard lower bound this anchor places on the focal birth year.
    :param high: a hard upper bound this anchor places on the focal birth year.
    :param point: a soft best-guess year pulled toward this anchor.
    :param weight: importance of *point* in the weighted average.
    """

    kind: str
    year: int
    low: int
    high: int
    point: int
    weight: float


@dataclass(frozen=True)
class Estimate:
    """A resolved birth-year estimate snapped to a decade."""

    lo: int
    hi: int
    point: int
    decade: int
    confidence: str
    n_anchors: int
    dropped: tuple[str, ...] = ()
    soft_dropped: bool = False


# Anchors that are *derived* through a model (a recorded death year inverted
# via the lifespan-prior table) rather than recorded as a relational fact.
# They are dropped before recorded correlational anchors when the two groups
# contradict, so a population prior never vetoes a recorded date.  The full
# drop ordering lives in ``_DROP_RANK`` below.
_SOFT_KINDS = frozenset({"death", "death_L1", "death_L2", "death_L3", "burial", "cohort"})

# Per-kind drop precedence (lower = dropped first when anchors disagree).
# Most-derived/least-trustworthy first; direct biological constraints (parent,
# child, grandparent, grandchild, census) are never preferred to be dropped
# over a cohort anchor of equivalent trust.
_LAST = 99
_DROP_RANK: dict[str, int] = {
    # Tier 0: most derived, most trust-discardable first
    "death": 0,
    "death_L1": 10,
    "death_L2": 20,
    "death_L3": 30,
    "burial": 0,
    "cohort": 5,  # weakest prior (population median), dropped before death tiers
    # Tier 1: distant cohort (aunt/uncle, great-grand)
    "great-grandparent": 50,
    "great-grandchild": 50,
    "aunt_uncle": 60,
    # Tier 2: near cohort (sibling, spouse, marriage)
    "marriage": 70,
    "sibling": 80,
    "spouse": 85,
    # Tier 3: direct biological / census — dropped only as a last resort
    "grandparent": 90,
    "grandchild": 90,
    "census": 95,
    "baptism": 95,
    "eldest": 99,
    "parent": 98,
    "child": 99,
}


# Per-anchor scores.  Direct logical constraints (parent, child) and recorded
# ages (census) are the strongest; each additional generation or step away
# from a direct constraint lowers the score.
_SCORES: dict[str, float] = {
    # Direct constraints:
    "parent": 3.0,
    "child": 3.0,
    "census": 2.5,
    "baptism": 2.5,
    # Eldest known child - a strict "focal was born before this child" constraint.
    "eldest": 3.0,
    # One generation further:
    "grandparent": 1.5,
    "grandchild": 1.5,
    # Two generations further:
    "great-grandparent": 0.5,
    "great-grandchild": 0.5,
    # Heuristic priors (correlational, not logical):
    "spouse": 1.5,
    "sibling": 1.0,
    "aunt_uncle": 0.75,
    "marriage": 1.0,
    # Death-year anchors (focal or a dead relative, birth missing).  A recorded
    # death inverts to a birth bound via the era-aware lifespan prior
    # (``gedwerk.core.lifespan``); that inversion is itself estimated, so a
    # death anchor scores just below the equal-level *birth* anchors.
    "death": 2.5,
    "death_L1": 2.0,
    "death_L2": 1.5,
    "death_L3": 1.0,
    # Burial year: treated like a death year (inverted through lifespan prior);
    # same soft/model-derived tier as death.
    "burial": 2.5,
    # Population median prior: a weak cohort signal, weaker than any
    # individual-relationship anchor. Helps borderline anchors (single low-
    # score relative) cross the "low" confidence threshold without ever
    # overriding a specific recorded year.
    "cohort": 0.5,
}

_HIGH_MIN_SCORE = 5.0
_HIGH_MAX_BAND = 20
_MEDIUM_MIN_SCORE = 2.0
_MEDIUM_MAX_BAND = 40
_LOW_MAX_BAND = 50
# Below this total score we produce no estimate at all: a single weak anchor
# (a lone great-grandparent, aunt, or death year, each 0.5) is not enough.
_MIN_SCORE_TO_EMIT = 1.0


def to_decade(point: int) -> int:
    """Snap a year to its 10-year bucket (1953 -> 1950, 1965 -> 1960)."""
    return point - (point % 10)


def estimate(anchors: Sequence[Anchor]) -> Estimate | None:
    """Resolve *anchors* to a banded decade estimate, or ``None`` when too weak.

    Anchors are dropped in an order of trustworthiness (most-derived first)
    until the survivors agree on a band, so a broad cohort prior can never
    veto a tight biological constraint.  See the module docstring for scoring
    and confidence rules.
    """
    if not anchors:
        return None
    used = list(anchors)
    dropped: list[Anchor] = []
    while used and not _fits(used):
        victim = min(used, key=lambda a: _DROP_RANK.get(a.kind, _LAST))
        used = [a for a in used if a is not victim]
        dropped.append(victim)
    if not used:
        return None
    return _build(used, dropped)


def _fits(anchors: Sequence[Anchor]) -> bool:
    lo = max(a.low for a in anchors)
    hi = min(a.high for a in anchors)
    return lo <= hi and (hi - lo) <= _LOW_MAX_BAND


def _build(anchors: Sequence[Anchor], dropped: Sequence[Anchor]) -> Estimate | None:
    lo = max(a.low for a in anchors)
    hi = min(a.high for a in anchors)
    if lo > hi:
        return None
    band = hi - lo
    if band > _LOW_MAX_BAND:
        return None

    score = sum(_SCORES.get(a.kind, 0.0) for a in anchors)
    point = max(lo, min(hi, _weighted_point(anchors)))
    decade = to_decade(point)

    if score >= _HIGH_MIN_SCORE and band <= _HIGH_MAX_BAND:
        confidence = "high"
    elif score >= _MEDIUM_MIN_SCORE and band <= _MEDIUM_MAX_BAND:
        confidence = "medium"
    else:
        if score < _MIN_SCORE_TO_EMIT:
            return None  # too weak to produce any estimate at all
        confidence = "low"
    return Estimate(
        lo=lo,
        hi=hi,
        point=point,
        decade=decade,
        confidence=confidence,
        n_anchors=len(anchors),
        dropped=tuple(a.kind for a in dropped),
        soft_dropped=any(a.kind in _SOFT_KINDS for a in dropped),
    )


def _weighted_point(anchors: Sequence[Anchor]) -> int:
    total_weight = sum(a.weight for a in anchors)
    if total_weight <= 0:
        return int((anchors[0].point + anchors[-1].point) / 2)
    weighted = sum(a.point * a.weight for a in anchors)
    return int(round(weighted / total_weight))


def best_guess(anchors: Sequence[Anchor]) -> int | None:
    """Best-estimate birth year from *anchors* with no confidence threshold.

    Computes a weighted average clamped to the anchors' [lo, hi] band.
    Returns ``None`` when *anchors* is empty.  The result is a soft privacy
    signal only — never write it directly to the GEDCOM tree.
    """
    if not anchors:
        return None
    point = _weighted_point(anchors)
    lo = max(a.low for a in anchors)
    hi = min(a.high for a in anchors)
    if lo <= hi:
        return int(max(lo, min(hi, point)))
    return int(point)


@dataclass(frozen=True)
class Cohort:
    """A cohort of recorded birth years for context.

    :param lo: lowest birth year in the cohort.
    :param hi: highest birth year in the cohort.
    :param point: trimmed mean (representative year).
    :param n: number of individuals in the cohort.
    """

    lo: int
    hi: int
    point: int
    n: int


@dataclass(frozen=True)
class Coarse:
    """A rough (report-only) birth-year estimate for an isolated individual.

    Used when no relational anchors produce a confident estimate but there is
    still enough context (cohort trimmed mean, lived-year ceiling) to give a hint.

    :param year: the suggested birth year (already snapped to a decade).
    :param note: a short human-readable rationale.
    """

    year: int
    note: str


def truncated_mean(years: Sequence[int], trim: float = 0.10) -> int:
    """A robust central tendency: mean of the middle portion of sorted values.

    Trims ``trim`` fraction (default 10%) from each end.  Falls back to the
    simple median when trimming would leave fewer than 2 values.
    """
    n = len(years)
    k = int(n * trim)
    if 2 * k >= n:
        return sorted(years)[n // 2]
    trimmed = sorted(years)[k : n - k]
    return round(sum(trimmed) / len(trimmed))


def cohort_stats(years: Sequence[int]) -> Cohort | None:
    """Reduce a non-empty list of cohort birth years to a :class:`Cohort`."""
    if not years:
        return None
    lo, hi = min(years), max(years)
    mid = truncated_mean(years)
    return Cohort(lo=lo, hi=hi, point=mid, n=len(years))


def coarse_estimate(
    cohort: Cohort,
    upper_bound: int | None = None,
    lived_years: int | None = None,
) -> Coarse | None:
    """Return a :class:`Coarse` estimate for an isolated individual.

    Combines the cohort trimmed mean with an optional ``upper_bound`` (last event
    year before which the person must have been born) and a ``lived_years``
    floor (from a record that implies the person was still alive).  The result
    is snapped to a decade.

    Returns ``None`` when neither a cohort nor any other context is available.
    """
    point = cohort.point
    ceiling: int | None = upper_bound
    floor: int | None = None

    if lived_years is not None:
        floor = (upper_bound if upper_bound is not None else point) - lived_years

    point = max(cohort.lo, min(cohort.hi, point))
    if ceiling is not None:
        point = min(point, ceiling)
    if floor is not None:
        point = max(point, floor)

    note = f"cohort trimmed mean {point} (n={cohort.n})"
    if upper_bound is not None:
        note += f", capped by event year {upper_bound}"
    if lived_years is not None:
        note += ", age-adjusted from lived record"

    return Coarse(year=to_decade(point), note=note)
