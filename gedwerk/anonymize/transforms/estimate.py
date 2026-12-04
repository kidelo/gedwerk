"""Birth-year estimation transformer.

Runs first in the pipeline (before the sensitive sweep) so it can see the
richest anchors: own ``CENS`` age-at-date, own ``MARR``/``DEAT``, and the full
birth-year blocks of parents, children, grandparents, grandchildren, siblings,
cousins, and spouse.  The sensitive sweep is unconditional and would otherwise
strip or reduce those blocks before estimation could use them.

**A recorded (given) birth year is fixed.**  The estimator never overwrites,
removes, or rewrites a year that is present on a record at the start of the
pipeline.

**The estimator only fills missing years.**  For every individual without a
birth year, walk their kinship graph up to three generations in both
directions plus their siblings, cousins, and spouse, collecting year anchors
(recorded years are the strongest; estimated years from a previous pass are a
weaker anchor).  Combine them into a banded decade estimate (see
:mod:`.birthyear`) and write it as a ``BIRT`` block with ``DATE ABT <decade>``.

**Iteration: 2..n passes until a fixpoint.**  An estimated year written in
pass *k* can serve as an anchor for a still-missing year in pass *k+1*, and so
on.  Passes iterate until one writes nothing (guaranteed to halt because a
person is filled at most once: once filled, the person is skipped forever).

**Learned age-difference prior (optional).**  When the operator enables the
pipeline's age prior, a :class:`~gedwerk.core.ageprior.AgePrior` is learned
from the pedigree's recorded parent-offspring and sibling groups and used to
*narrow* each anchor's band, *blend* each anchor's point, and *rescale* each
anchor's weight.  The heuristic anchors remain the safety floor: the prior
never widens a band and never removes an anchor — it only refines them.  If
the pedigree is too sparse for the prior to be trustworthy, the heuristic
anchors are used unchanged (see the gate in :mod:`gedwerk.core.ageprior`).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ...core.ageprior import AgePrior, refine_anchor
from ...core.birthyear import (
    Anchor,
    Coarse,
    Estimate,
    best_guess,
    coarse_estimate,
    cohort_stats,
    estimate,
    to_decade,
)
from ...core.lifespan import est_birth_from_death
from .base import PipelineContext, Transformer

if TYPE_CHECKING:
    from gedcom.element.element import Element

LOG = logging.getLogger(__name__)

# Age-at-a-child (focal's own age when the anchor child was born).  A mother's
# window is tighter than an older man's; a father's is wider.
_MATING = {"mother": (12, 45), "father": (10, 60)}

# Age-at-grandchild (focal's own age when a grandchild was born), used for
# the loose bounds a grand-generation relative contributes.  Windows expand
# with each further generation because the uncertainty grows.
_GRANDPARENT = (25, 70)
_GREATGRANDPARENT = (45, 95)

# Age-at-marriage used to turn a marriage year into a birth-year point.
_MARRIAGE_AGE = {"M": 25, "F": 21}

# Weights for soft-point anchors.  Aligned with the "score" weights in
# ``gedwerk.core.birthyear``: more direct / stronger information pulls the
# point estimate harder.
_W_PARENT = 3.0
_W_CHILD = 3.0
_W_CENSUS = 2.5
_W_SPOUSE = 1.5
_W_MARRIAGE = 1.0
_W_SIBLING = 1.0
_W_AUNT_UNCLE = 0.75
_W_GRAND = 1.5
_W_GREAT = 0.5
_W_DEATH = 2.5
_W_DEATH_L2 = 1.5
_W_DEATH_L3 = 1.0
_W_BAPTISM = 2.5
_W_BURIAL = 2.5
_W_DEATH_L1 = 2.0
_W_COHORT = 1.0


@dataclass
class _Graph:
    """Kinship pointers for one individual, resolved from the FAM records."""

    sex: str
    parents: set[str] = field(default_factory=set)
    children: set[str] = field(default_factory=set)
    siblings: set[str] = field(default_factory=set)
    spouse: set[str] = field(default_factory=set)


class _KinshipIndex:
    """Precomputed kinship graph over all INDI/FAM records in the pedigree."""

    def __init__(self, records: dict[str, Element]) -> None:
        self._indis = {p: el for p, el in records.items() if el.get_tag() == "INDI"}
        self._graph: dict[str, _Graph] = {
            pointer: _Graph(_sex_of(el)) for pointer, el in self._indis.items()
        }
        for element in records.values():
            if element.get_tag() == "FAM":
                self._index_family(element)

    def _index_family(self, fam: Element) -> None:
        children: list[str] = []
        husband = wife = ""
        for child in fam.get_child_elements():
            tag = child.get_tag()
            if tag == "CHIL":
                children.append(child.get_value())
            elif tag == "HUSB":
                husband = child.get_value()
            elif tag == "WIFE":
                wife = child.get_value()
        parents = [p for p in (husband, wife) if p in self._graph]
        for c in children:
            if c not in self._graph:
                continue
            self._graph[c].parents.update(parents)
            self._graph[c].siblings.update(x for x in children if x != c and x in self._graph)
            for p in parents:
                self._graph[p].children.add(c)
        if husband in self._graph and wife in self._graph and husband != wife:
            self._graph[husband].spouse.add(wife)
            self._graph[wife].spouse.add(husband)

    def _parents(self, pointer: str) -> set[str]:
        return set(self._graph.get(pointer, _Graph("")).parents)

    def _children(self, pointer: str) -> set[str]:
        return set(self._graph.get(pointer, _Graph("")).children)

    def siblings(self, pointer: str) -> set[str]:
        return set(self._graph.get(pointer, _Graph("")).siblings)

    def spouse(self, pointer: str) -> set[str]:
        return set(self._graph.get(pointer, _Graph("")).spouse)

    def sex_of(self, pointer: str) -> str:
        return self._graph.get(pointer, _Graph("")).sex

    def ancestor_levels(self, pointer: str, depth: int) -> dict[str, int]:
        return _expand_levels(pointer, self._parents, depth)

    def descendant_levels(self, pointer: str, depth: int) -> dict[str, int]:
        return _expand_levels(pointer, self._children, depth)


def _expand_levels(start: str, step: Callable[[str], set[str]], depth: int) -> dict[str, int]:
    """Map every node reachable within *depth* *step* hops of *start* to its
    (minimum) generation distance (BFS)."""
    levels: dict[str, int] = {}
    frontier: set[str] = {start}
    for distance in range(1, depth + 1):
        nxt = {q for p in frontier for q in step(p)} - set(levels)
        if not nxt:
            break
        for node in nxt:
            levels[node] = distance
        frontier = nxt
    return levels


def _sex_of(el: Element) -> str:
    for child in el.get_child_elements():
        if child.get_tag() == "SEX":
            value: str = child.get_value()
            return value.strip().upper()[:1]
    return ""


def _year_of(el: Element, event: str) -> int | None:
    """Recorded year of the first *event* with a usable DATE (BIRT/DEAT/MARR)."""
    from ...core.dates import extract_year

    for child in el.get_child_elements():
        if child.get_tag() != event:
            continue
        for grandchild in child.get_child_elements():
            if grandchild.get_tag() == "DATE":
                return extract_year(grandchild.get_value())
    return None


def _birth_year(el: Element) -> int | None:
    """The recorded or estimated birth year on *el*, or ``None`` when missing."""
    return _year_of(el, "BIRT")


def _death_year(el: Element) -> int | None:
    return _year_of(el, "DEAT")


def _death_or_burial_year(el: Element) -> int | None:
    """Death or burial year (whichever is recorded, preferring DEAT)."""
    y = _year_of(el, "DEAT")
    if y is not None:
        return y
    return _year_of(el, "BURI")


def _marriage_year(el: Element) -> int | None:
    return _year_of(el, "MARR")


def _census_anchor(record: Element) -> Anchor | None:
    """A ``CENS`` age-at-date block is a near-exact recorded birth year."""
    from ...core.dates import extract_year

    for child in record.get_child_elements():
        if child.get_tag() != "CENS":
            continue
        year: int | None = None
        age: int | None = None
        for grandchild in child.get_child_elements():
            tag = grandchild.get_tag()
            if tag == "DATE":
                year = extract_year(grandchild.get_value())
            elif tag in ("AGE", "AGI"):
                raw: str = grandchild.get_value()
                if raw.strip().lstrip("-").isdigit():
                    age = int(raw.strip())
        if year is not None and age is not None:
            birth = year - age
            return Anchor(
                kind="census",
                year=birth,
                low=birth - 1,
                high=birth + 1,
                point=birth,
                weight=_W_CENSUS,
            )
    return None


class _Collector:
    """Assemble the list of anchors for one focal individual."""

    def __init__(
        self, records: dict[str, Element], idx: _KinshipIndex, focal: str, max_depth: int
    ) -> None:
        self._records = records
        self._idx = idx
        self._focal = focal
        self._depth = max_depth
        self._out: list[Anchor] = []
        self._notes: list[str] = []

    @property
    def notes(self) -> list[str]:
        return list(self._notes)

    def run(self) -> list[Anchor]:
        el = self._records.get(self._focal)
        if el is None:
            return self._out
        self._own(el)
        self._parents()
        self._children()
        self._siblings()
        self._spouse()
        self._aunts_uncles()
        self._deeper(
            nodes=self._idx.ancestor_levels(self._focal, self._depth),
            immediate=self._idx._parents(self._focal),
            older_generation=True,
        )
        self._deeper(
            nodes=self._idx.descendant_levels(self._focal, self._depth),
            immediate=self._idx._children(self._focal),
            older_generation=False,
        )
        self._dead_relatives(
            nodes=self._idx.ancestor_levels(self._focal, self._depth),
            older_generation=True,
        )
        self._dead_relatives(
            nodes=self._idx.descendant_levels(self._focal, self._depth),
            older_generation=False,
        )
        self._cohort_anchor()
        return self._out

    def _own(self, el: Element) -> None:
        marriage = _marriage_year(el)
        if marriage is not None:
            base = marriage - _MARRIAGE_AGE.get(self._idx.sex_of(self._focal), 22)
            self._out.append(
                Anchor(
                    kind="marriage",
                    year=marriage,
                    low=marriage - 40,
                    high=marriage - 15,
                    point=base,
                    weight=_W_MARRIAGE,
                )
            )
        death = _death_year(el)
        if death is not None:
            span = est_birth_from_death(death, self._idx.sex_of(self._focal))
            self._out.append(
                Anchor(
                    kind="death",
                    year=death,
                    low=span.lo,
                    high=span.hi,
                    point=span.midpoint,
                    weight=_W_DEATH,
                )
            )
            self._notes.append(f"own death {death} (birth approx. {span.midpoint})")
        cens = _census_anchor(el)
        if cens is not None:
            self._out.append(cens)
        # Baptism (BAPM or CHR): a recorded event within a few days/weeks of birth.
        baptism_y = None
        for tag in ("BAPM", "CHR"):
            baptism_y = _year_of(el, tag)
            if baptism_y is not None:
                break
        if baptism_y is not None:
            self._out.append(
                Anchor(
                    kind="baptism",
                    year=baptism_y,
                    low=baptism_y - 1,
                    high=baptism_y + 1,
                    point=baptism_y,
                    weight=_W_BAPTISM,
                )
            )
            self._notes.append(f"baptism approx {baptism_y}")
        # Burial: treated as a death year (inverted through lifespan prior).
        burial_y = _year_of(el, "BURI")
        if burial_y is not None:
            span = est_birth_from_death(burial_y, self._idx.sex_of(self._focal))
            self._out.append(
                Anchor(
                    kind="burial",
                    year=burial_y,
                    low=span.lo,
                    high=span.hi,
                    point=span.midpoint,
                    weight=_W_BURIAL,
                )
            )
            self._notes.append(f"burial {burial_y} (birth approx. {span.midpoint})")

    def _parents(self) -> None:
        for p in self._idx._parents(self._focal):
            y = self._best_year_for(p)
            if y is None:
                continue
            lo, hi = _MATING.get(
                "mother" if self._idx.sex_of(p) == "F" else "father", _MATING["father"]
            )
            self._out.append(
                Anchor(
                    kind="parent",
                    year=y,
                    low=y + lo,
                    high=y + hi,
                    point=y + (lo + hi) // 2,
                    weight=_W_PARENT,
                )
            )

    def _children(self) -> None:
        years = []
        for c in self._idx._children(self._focal):
            y = self._best_year_for(c)
            if y is not None:
                years.append(y)
        if not years:
            return
        youngest = min(years)
        self._out.append(
            Anchor(
                kind="eldest",
                year=youngest,
                low=youngest - _MATING["father"][1],
                high=youngest - _MATING["mother"][0],
                point=youngest - 25,
                weight=_W_CHILD,
            )
        )

    def _siblings(self) -> None:
        for s in self._idx.siblings(self._focal):
            y = self._best_year_for(s)
            if y is None:
                continue
            self._out.append(
                Anchor(kind="sibling", year=y, low=y - 15, high=y + 15, point=y, weight=_W_SIBLING)
            )

    def _spouse(self) -> None:
        for sp in self._idx.spouse(self._focal):
            y = self._best_year_for(sp)
            if y is None:
                continue
            self._out.append(
                Anchor(kind="spouse", year=y, low=y - 10, high=y + 10, point=y, weight=_W_SPOUSE)
            )

    def _aunts_uncles(self) -> None:
        """Anchor the focal to a parent's recorded sibling (the focal's aunt/uncle).

        Aunts/uncles occupy the same generation as the parent, so their recorded
        birth year bounds the focal to roughly one generation later.
        """
        seen: set[str] = set()
        for p in self._idx._parents(self._focal):
            seen.update(self._idx.siblings(p))
        for sib in seen:
            y = self._best_year_for(sib)
            if y is None:
                continue
            lo, hi = _GRANDPARENT
            self._out.append(
                Anchor(
                    kind="aunt_uncle",
                    year=y,
                    low=y + lo,
                    high=y + hi,
                    point=y + (lo + hi) // 2,
                    weight=_W_AUNT_UNCLE,
                )
            )

    def _dead_relatives(self, nodes: dict[str, int], older_generation: bool) -> None:
        """Anchor the focal to a relative that has DEAT but no BIRT.

        The relative's death year inverts (via the era/sex-aware lifespan
        prior) to an implied birth year, which then bounds the focal person
        with the same generation-gap windows used for recorded birth years.
        Relatives with a recorded birth are handled by :meth:`_deeper`.
        """
        for pointer, level in nodes.items():
            if pointer == self._focal or level < 1:
                continue
            rec = self._records.get(pointer)
            if rec is None or _birth_year(rec) is not None:
                continue
            death = _death_or_burial_year(rec)
            if death is None:
                continue
            implied_birth = est_birth_from_death(death, self._idx.sex_of(pointer)).midpoint
            self._notes.append(
                f"{'ancestor' if older_generation else 'descendant'} d. {death}, "
                f"no birth (approx. {implied_birth})"
            )
            if level == 1:
                lo_gap, hi_gap = 10, _MATING["father"][1]
                kind, weight = "death_L1", _W_DEATH_L1
            elif level == 2:
                lo_gap, hi_gap = _GRANDPARENT
                kind, weight = "death_L2", _W_DEATH_L2
            else:
                lo_gap, hi_gap = _GREATGRANDPARENT
                kind, weight = "death_L3", _W_DEATH_L3
            if older_generation:
                self._out.append(
                    Anchor(
                        kind=kind,
                        year=implied_birth,
                        low=implied_birth + lo_gap,
                        high=implied_birth + hi_gap,
                        point=implied_birth + (lo_gap + hi_gap) // 2,
                        weight=weight,
                    )
                )
            else:
                self._out.append(
                    Anchor(
                        kind=kind,
                        year=implied_birth,
                        low=implied_birth - hi_gap,
                        high=implied_birth - lo_gap,
                        point=implied_birth - (lo_gap + hi_gap) // 2,
                        weight=weight,
                    )
                )

    def _deeper(self, nodes: dict[str, int], immediate: set[str], older_generation: bool) -> None:
        """Broad cohort bounds from grand-generation relatives (either direction).

        Immediate children / parents are handled separately (with their own
        tighter windows); here only generation-2 relatives (grandparents /
        grandchildren) and beyond contribute, each with a window that widens
        with distance.  A lone grand-generation anchor is a weak cohort prior,
        so it only reaches an estimate when combined with other anchors.
        """
        for r, level in nodes.items():
            if r in immediate:
                continue
            y = self._best_year_for(r)
            if y is None:
                continue
            if level == 2:
                lo, hi, w = _GRANDPARENT[0], _GRANDPARENT[1], _W_GRAND
            else:
                lo, hi, w = _GREATGRANDPARENT[0], _GREATGRANDPARENT[1], _W_GREAT
            if older_generation:
                kind = "grandparent" if level == 2 else "great-grandparent"
                self._out.append(
                    Anchor(
                        kind=kind,
                        year=y,
                        low=y + lo,
                        high=y + hi,
                        point=y + (lo + hi) // 2,
                        weight=w,
                    )
                )
            else:
                kind = "grandchild" if level == 2 else "great-grandchild"
                self._out.append(
                    Anchor(
                        kind=kind,
                        year=y,
                        low=y - hi,
                        high=y - lo,
                        point=y - (lo + hi) // 2,
                        weight=w,
                    )
                )

    def _birth(self, pointer: str) -> int | None:
        rec = self._records.get(pointer)
        if rec is None:
            return None
        return _birth_year(rec)

    def _best_year_for(self, pointer: str) -> int | None:
        """Best recorded or census-derived birth year for a relative record."""
        y = self._birth(pointer)
        if y is not None:
            return y
        rec = self._records.get(pointer)
        if rec is not None:
            cens = _census_anchor(rec)
            if cens is not None:
                return cens.year
        return None

    def _cohort_anchor(self) -> None:
        """Add a soft prior anchor from the median birth year across the tree."""
        years: list[int] = []
        for p, rec in self._records.items():
            if p == self._focal:
                continue
            y = _birth_year(rec)
            if y is None:
                cens = _census_anchor(rec)
                if cens is not None:
                    y = cens.year
            if y is not None:
                years.append(y)
        if len(years) < 3:
            return
        cohort = cohort_stats(years)
        if cohort is None:
            return
        median = cohort.point
        self._out.append(
            Anchor(
                kind="cohort",
                year=median,
                low=median - 20,
                high=median + 20,
                point=median,
                weight=_W_COHORT,
            )
        )

    def _coarse(self) -> Coarse | None:
        """Rough (report-only) estimate for an isolated or anchor-free individual.

        Uses the cohort median (all recorded birth years in the file) and an
        optional event-year ceiling (NATU, EMIG, IMMI or BURI).
        """
        years: list[int] = []
        for p, rec in self._records.items():
            if p == self._focal:
                continue
            y = _birth_year(rec)
            if y is None:
                cens = _census_anchor(rec)
                if cens is not None:
                    y = cens.year
            if y is not None:
                years.append(y)
        cohort = cohort_stats(years)
        el = self._records.get(self._focal)
        upper: int | None = None
        if el is not None:
            for tag in ("NATU", "EMIG", "IMMI", "BURI"):
                y = _year_of(el, tag)
                if y is not None:
                    upper = y - 20 if upper is None else max(upper, y - 20)
        if cohort is None:
            if upper is not None:
                return Coarse(year=to_decade(upper - 20), note=f"live-year from event {upper}")
            return None
        return coarse_estimate(cohort, upper, lived_years=None)


class EstimateBirthTransformer(Transformer):
    """Add a ``BIRT`` / ``DATE ABT <decade>`` estimate to every individual without one."""

    # Anchor kind -> age-prior column to consult for refinement.  None means
    # "the prior has no column that applies to this kind" (heuristic anchor is
    # used unchanged).  ``parent`` / ``eldest`` / ``aunt_uncle`` are all
    # resolved at call time to the denser of M / P (a sibling-of-a-parent is
    # in the same generation as the parent, so the PO gap distribution is the
    # right learned reference).
    _PRIOR_COL: dict[str, str | None] = {
        "parent": "PO",  # resolved at runtime to "M" or "P"
        "eldest": "PO",
        "aunt_uncle": "PO",
        "sibling": "FS",
        "grandparent": "Grand",
        "grandchild": "Grand",
        "great-grandparent": "Great",
        "great-grandchild": "Great",
    }

    def __init__(
        self,
        min_confidence: str = "low",
        max_depth: int = 3,
        prior: AgePrior | None = None,
        style: str = "abt",
    ) -> None:
        self._min_confidence = min_confidence
        self._max_depth = max_depth
        self._prior = prior
        self._style = style

    def _refine(self, anchor: Anchor) -> Anchor:
        if self._prior is None:
            return anchor
        col = self._PRIOR_COL.get(anchor.kind)
        if col == "PO":
            # Use the denser PO column: the one with more recorded pairs (the
            # richer sample is a more reliable estimator of the gap).
            n_m = self._prior.n_of("M")
            n_p = self._prior.n_of("P")
            col = "M" if n_m >= n_p else "P"
        elif col is None:
            return anchor
        return refine_anchor(anchor, self._prior, col)

    def transform(self, root: Element, ctx: PipelineContext) -> None:
        idx = _KinshipIndex(ctx.records)
        # A given/recorded birth year is fixed: never overwritten, in this or
        # any later pass.  The estimator only ever *fills* a missing year - it
        # never removes or replaces one already present.  A value filled in
        # pass k may seed a fill for another empty person in pass k+1, so we
        # iterate passes 2..n until a pass writes nothing (a fixpoint).  The
        # loop halts because the set of people without a birth year only
        # shrinks: each filled person is skipped forever after.
        estimated_total = 0
        while True:
            changed = self._one_pass(root, ctx, idx)
            estimated_total += changed
            if changed == 0:
                break
        if estimated_total:
            LOG.info("birth-year estimation: %d estimate(s) across passes", estimated_total)
        else:
            LOG.info("birth-year estimation: no individuals estimated")

    def _one_pass(self, root: Element, ctx: PipelineContext, idx: _KinshipIndex) -> int:
        written = 0
        for child in list(root.get_child_elements()):
            if child.get_tag() != "INDI":
                continue
            pointer: str = child.get_pointer()
            if not pointer:
                continue
            if _birth_year(child) is not None:
                # Recorded (not us) or filled earlier this run (we): either way
                # we leave it alone.  The reporter already captured whichever
                # pass did the work with the real band / note.
                continue
            reporter = ctx.reporter
            collector = _Collector(ctx.records, idx, pointer, self._max_depth)
            anchors = collector.run()
            if self._prior is not None:
                anchors = [self._refine(a) for a in anchors]
            anchor_kinds: tuple[str, ...] = tuple(sorted({a.kind for a in anchors}))
            est = estimate(anchors)
            if est is not None:
                ctx.estimated_years[pointer] = est.decade
            if est is None:
                # Try a coarse (report-only) estimate before giving up.
                coarse = collector._coarse()
                if coarse is not None:
                    ctx.estimated_years[pointer] = coarse.year
                    if reporter is not None:
                        reporter.note_estimate(
                            pointer, coarse.year, "coarse", coarse.note, anchor_kinds
                        )
                else:
                    _guess = best_guess(anchors)
                    if _guess is not None:
                        ctx.estimated_years[pointer] = _guess
                    if reporter is not None:
                        note = (
                            "no usable anchors, no cohort context"
                            if not collector.notes
                            else "; ".join(collector.notes)
                        )
                        reporter.note_estimate(pointer, None, "", note, anchor_kinds)
                continue
            elif _below_threshold(est.confidence, self._min_confidence):
                if reporter is not None:
                    note = f"below min_confidence={self._min_confidence}"
                    if collector.notes:
                        note += " | " + "; ".join(collector.notes[:2])
                    reporter.note_estimate(pointer, None, "", note, anchor_kinds)
                continue
            _write_estimate(child, est, self._style)
            written += 1
            if reporter is not None:
                note = f"band {est.lo}-{est.hi} ({est.n_anchors} anchors)"
                if est.dropped:
                    dropped_kinds = ", ".join(sorted(set(est.dropped)))
                    note += f" | dropped conflicting anchor(s): {dropped_kinds}"
                if collector.notes:
                    note += " | " + "; ".join(collector.notes[:2])
                reporter.note_estimate(pointer, est.decade, est.confidence, note, anchor_kinds)
        return written


_LEVEL = {"low": 0, "medium": 1, "high": 2}


def _below_threshold(actual: str, minimum: str) -> bool:
    return _LEVEL.get(actual, 0) < _LEVEL.get(minimum, 0)


def _write_estimate(individual: Element, est: Estimate, style: str) -> None:
    """Add (or update) the ``BIRT / DATE`` estimate for *individual*.

    ``style``:
      * ``"abt"``       -> ``ABT <decade>`` (privacy mode, current behaviour).
      * ``"est_range"`` -> ``EST BET <lo> AND <hi>`` (annotate mode; a from-to
        band of the estimate).  A zero-width band becomes ``EST <lo>``.

    Idempotent: an existing BIRT block's DATE is overwritten in place, never
    duplicated.
    """
    date_value = _format_estimate(est, style)
    for child in list(individual.get_child_elements()):
        if child.get_tag() != "BIRT":
            continue
        for grandchild in list(child.get_child_elements()):
            if grandchild.get_tag() == "DATE":
                grandchild.set_value(date_value)
                return
        child.new_child_element("DATE", value=date_value)
        return
    birt = individual.new_child_element("BIRT")
    birt.new_child_element("DATE", value=date_value)


def _format_estimate(est: Estimate, style: str) -> str:
    if style == "est_range":
        if est.lo == est.hi:
            return f"EST {est.lo}"
        return f"EST BET {est.lo} AND {est.hi}"
    return f"ABT {est.decade}"
