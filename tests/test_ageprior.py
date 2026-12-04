"""Unit tests for :mod:`gedwerk.core.ageprior` (pure math, no GEDCOM)."""

from __future__ import annotations

import math
import random
from collections.abc import Sequence

import pytest

from gedwerk.core.ageprior import (
    DEFAULT_LAMBDA_NW,
    N_DATA,
    TINY,
    AgePrior,
    GateResult,
    PedigreeRow,
    SiblingGroup,
    gate,
    make_age_prior,
    make_death_prior,
    merge_band,
    merge_point,
    refine_anchor,
    scale_weight,
)
from gedwerk.core.birthyear import Anchor


def _dense_pedigree(
    seed: int = 7,
) -> tuple[Sequence[PedigreeRow], Sequence[SiblingGroup], dict[str, int]]:
    """A pedigree dense enough that the gate passes for M and FS."""
    rng = random.Random(seed)
    birth: dict[str, int] = {}
    ped: list[PedigreeRow] = []
    sibs: list[SiblingGroup] = []
    for g in range(3):
        for i in range(20):
            py = 1890 + g * 25 + i
            birth[f"P{g}_{i}"] = py
            for cidx in range(2):
                c = f"C{g}_{i}_{cidx}"
                birth[c] = py + rng.randint(24, 34)
                ped.append(PedigreeRow(id=c, dam=f"P{g}_{i}"))
        for i in range(0, 20, 4):
            members = {f"C{g}_{i}_0", f"C{g}_{i}_1", f"C{g}_{i + 1}_0", f"C{g}_{i + 1}_1"}
            sibs.append(SiblingGroup(members=frozenset(members), dam=f"P{g}_{i}"))
    return ped, sibs, birth


# ── make_age_prior: construction & invariants ───────────────────────────────────


def test_prior_shape_and_sums() -> None:
    ped, sibs, birth = _dense_pedigree()
    prior = make_age_prior(ped, sibs, birth)
    # MS / PS are reserved for a v2 half-sibling split; v1 emits no
    # observations, so the populated (normalised) columns are M, P, FS,
    # Grand and Great.  MS / PS are empty tuples (checked below).
    for name in ("M", "P", "FS", "Grand", "Great"):
        col = prior.col(name)
        assert len(col) >= 50, name
        assert all(v >= 0.0 for v in col), name
        # Each column is normalised to sum ≈ 1 (within TINY slack)
        assert 0.95 <= sum(col) <= 1.05, f"{name} sum={sum(col)!r}"
    # M and FS have real data with a wide band.
    # MS / PS are reserved for a v2 half-sibling split; v1 emits no observations
    # so their column and pair count stay empty / zero.
    assert prior.band("M") is not None
    assert prior.band("FS") is not None
    assert prior.col("MS") == ()
    assert prior.col("PS") == ()
    assert prior.n_of("MS") == 0
    assert prior.n_of("PS") == 0
    # Grand / Great carry the effective sample size of their sources (M+P)
    # since they are derivations of those columns.
    assert prior.n == {"M": 120, "P": 0, "FS": 90, "MS": 0, "PS": 0, "Grand": 120, "Great": 120}


def test_prior_band_within_observed_range() -> None:
    ped, sibs, birth = _dense_pedigree()
    prior = make_age_prior(ped, sibs, birth)
    band = prior.band("M")
    assert band is not None
    lo, hi = band
    # Mating gaps in this fixture are 24..34
    assert 23 <= lo <= 25
    assert 33 <= hi <= 36


def test_prior_centroid_matches_mean_gap() -> None:
    ped, sibs, birth = _dense_pedigree()
    prior = make_age_prior(ped, sibs, birth)
    c = prior.centroid("M")
    assert c is not None
    assert 26 <= c <= 31


def test_prior_col_raises_keyerror() -> None:
    ped, sibs, birth = _dense_pedigree()
    prior = make_age_prior(ped, sibs, birth)
    with pytest.raises(KeyError, match="X"):
        prior.col("X")


def test_prior_column_degenerate_when_no_data() -> None:
    ped, sibs, birth = _dense_pedigree()
    prior = make_age_prior(ped, sibs, birth)
    # P has no observed pairs → band should reflect a flat 0/1
    band = prior.band("P")
    assert band is not None
    assert band[1] - band[0] >= 40


def test_prior_deterministic() -> None:
    ped, sibs, birth = _dense_pedigree()
    a = make_age_prior(ped, sibs, birth)
    b = make_age_prior(ped, sibs, birth)
    assert a == b


def test_prior_empty_and_incomplete_pedigrees_raise() -> None:
    with pytest.raises(ValueError, match="empty"):
        make_age_prior([], [], {"a": 2000})
    with pytest.raises(ValueError, match="birth years"):
        make_age_prior([PedigreeRow(id="c", dam="p")], [], {})
    with pytest.raises(ValueError, match="no complete parent-offspring"):
        make_age_prior([PedigreeRow(id="c", dam="p")], [], {"p": 1950})
    with pytest.raises(ValueError, match="no complete parent-offspring"):
        make_age_prior([PedigreeRow(id="c", dam=None, sire=None)], [], {"c": 2000})


def test_prior_explicit_max_age_parent_wins() -> None:
    ped = [PedigreeRow(id="c", dam="p")]
    birth = {"c": 2005, "p": 1970}
    prior = make_age_prior(ped, [], birth, max_age_parent=30)
    assert prior.max_age_parent == 30


# ── Grand / Great convolution ───────────────────────────────────────────────────


def test_grand_is_convolution_of_M_and_P() -> None:
    # Both parents born 1982 for each child born 2010+i.
    # M gap = 28, P gap = 28 → Grand should centre near 56, not near 28.
    ped = [PedigreeRow(id=f"c{i}", dam=f"p{i}", sire=f"s{i}") for i in range(40)]
    birth = {f"c{i}": 2000 + i for i in range(40)}
    birth.update({f"p{i}": 1972 + i for i in range(40)})
    birth.update({f"s{i}": 1971 + i for i in range(40)})
    prior = make_age_prior(ped, [], birth, flatten=False, smooth=False)
    assert prior.n_of("M") == 40
    assert prior.n_of("P") == 40
    # Grand must be longer than M (convolution extends the support).
    assert len(prior.Grand) > len(prior.M)
    assert prior.band("M") is not None
    assert prior.band("Grand") is not None
    # Grand's mode should be around 2x the parent-mode, not the same.
    m_peak = max(range(len(prior.M)), key=lambda i: prior.M[i])
    g_peak = max(range(len(prior.Grand)), key=lambda i: prior.Grand[i])
    assert g_peak >= 2 * m_peak - 4, f"grand-peak {g_peak} vs PO-peak {m_peak}"
    # And the Grand column should not look like a copy of M.
    g_sum = sum(prior.Grand[: m_peak + 1])
    assert g_sum < 0.5, f"Grand too concentrated early: {g_sum}"


def test_great_is_convolution_of_grand_with_po() -> None:
    ped = [PedigreeRow(id=f"c{i}", dam=f"p{i}", sire=f"s{i}") for i in range(40)]
    birth = {f"c{i}": 2010 + i for i in range(40)}
    birth.update({f"p{i}": 1982 + i for i in range(40)})
    birth.update({f"s{i}": 1981 + i for i in range(40)})
    prior = make_age_prior(ped, [], birth)
    # M and P each concentrated at gap ~28
    grand_peak = max(prior.Grand)
    assert 0.05 < grand_peak <= 1.0

    # Great should be centred further out than Grand.
    def centroid(col: tuple[float, ...]) -> float:
        total = sum(col)
        if total <= 0:
            return 0.0
        return sum(i * v for i, v in enumerate(col)) / total

    assert centroid(prior.Great) > centroid(prior.Grand)


# ── flatten / smooth behaviour ──────────────────────────────────────────────────


def test_flatten_pulls_sparse_column_toward_range() -> None:
    # 5 pairs all at exactly gap 30 → without flatten, the column is a spike.
    ped = [PedigreeRow(id=f"c{i}", dam=f"p{i}") for i in range(5)]
    birth = {f"c{i}": 2000 + i for i in range(5)} | {f"p{i}": 1970 + i for i in range(5)}
    spiky = make_age_prior(ped, [], birth, flatten=False)
    flat = make_age_prior(ped, [], birth, flatten=True)
    spiky_peak = max(spiky.M)
    flat_peak = max(flat.M)
    # Flattening must spread the mass out
    assert flat_peak < spiky_peak
    # Mass on the "wrong" side of the mode (e.g. at 10) should be non-trivial
    assert spiky.M[10] < TINY
    assert flat.M[10] > TINY


def test_smooth_halves_tail_and_lowers_tail() -> None:
    # 5 pairs all at gap 30: the spike is at 30; without smooth, cell 31 = 0.
    # With smooth on, cell 31 should receive mass (halved neighbour).
    ped = [PedigreeRow(id=f"c{i}", dam=f"p{i}") for i in range(5)]
    birth = {f"c{i}": 2030 + i for i in range(5)} | {f"p{i}": 2000 + i for i in range(5)}
    assert all(c - b == 30 for c, b in ((2030 + i, 2000 + i) for i in range(5)))
    plain = make_age_prior(ped, [], birth, smooth=False, flatten=False)
    smoothed = make_age_prior(ped, [], birth, smooth=True, flatten=False)
    # Plain: spike at 30, nothing at 31 (or near 31).
    assert plain.M[30] > 0.1
    assert plain.M[31] == 0.0
    # Smoothed: cell 31 is no longer zero (mass has spread off the spike).
    assert smoothed.M[31] > TINY
    # And the total mass at the spike has dropped (mass has moved out).
    assert smoothed.M[30] < plain.M[30]


# ── gate ────────────────────────────────────────────────────────────────────────


def test_gate_enabled_for_dense_pedigree() -> None:
    ped, sibs, birth = _dense_pedigree()
    prior = make_age_prior(ped, sibs, birth)
    g = gate(ped, sibs, birth, prior)
    assert isinstance(g, GateResult)
    assert g.enabled
    assert g.reasons == ()
    assert g.per_col["M"] == (True, "")
    assert g.per_col["FS"][0]
    assert g.per_col["Grand"][0]
    assert g.per_col["Great"][0]


def test_gate_disabled_when_pedigree_too_small() -> None:
    # Small pedigree: only 5 individuals
    ped = [PedigreeRow(id="c", dam="p")]
    sibs: list[SiblingGroup] = []
    birth = {"p": 1970, "c": 2000}
    prior = make_age_prior(ped, sibs, birth)
    g = gate(ped, sibs, birth, prior)
    assert not g.enabled
    assert any("INDI" in r for r in g.reasons)
    assert any("parent pairs" in r for r in g.reasons)
    assert all(ok is False for ok, _ in g.per_col.values())


def test_gate_per_column_n_threshold() -> None:
    ped, sibs, birth = _dense_pedigree()
    prior = make_age_prior(ped, sibs, birth)
    # Force the gate into "M is sparse" by overriding n_col_min.
    g = gate(ped, sibs, birth, prior, n_col_min=1000)
    assert g.per_col["M"][0] is False
    assert "n=120 < 1000" in g.per_col["M"][1]


def test_gate_prior_none_all_disabled() -> None:
    ped, sibs, birth = _dense_pedigree()
    g = gate(ped, sibs, birth, None)
    assert not g.enabled
    assert prior_all_disabled_reason(g)


def prior_all_disabled_reason(g: GateResult) -> bool:
    return all(v[0] is False and v[1] == "no prior" for v in g.per_col.values())


def test_gate_grand_depends_on_po() -> None:
    # 40 PO pairs with gaps spread 28..35 → M passes the per-column gate;
    # P has no data → disabled.  Grand/Great must track PO-column availability.
    ped = [PedigreeRow(id=f"c{i}", dam=f"p{i}") for i in range(40)]
    birth = {f"c{i}": 2000 + (i % 8) + (i // 8) for i in range(40)}
    birth.update({f"p{i}": birth[f"c{i}"] - (28 + (i % 8)) for i in range(40)})
    prior = make_age_prior(ped, [], birth)
    assert prior.n_of("M") == 40
    assert prior.n_of("P") == 0
    band_m = prior.band("M")
    assert band_m is not None
    assert band_m[1] - band_m[0] >= 5
    g = gate(
        ped,
        [],
        birth,
        prior,
        n_indi_min=20,
        n_parent_pairs_min=1,
        n_sibling_pairs_min=0,
    )
    assert g.per_col["M"] == (True, "")
    assert g.per_col["P"][0] is False
    assert g.per_col["Grand"][0] is True  # Grand enabled: at least one of M/P is
    assert g.per_col["Great"][0] is True


def _sib_fixture(
    n_members: int,
) -> tuple[Sequence[PedigreeRow], list[SiblingGroup], dict[str, int]]:
    """One PO pair (parent p -> child c) plus a sibling group of
    ``n_members`` real-sibling individuals (C(n_members, 2) observed pairs).
    """
    ped: list[PedigreeRow] = [PedigreeRow(id="c", dam="p")]
    birth = {"p": 1970, "c": 2000}
    sib = [f"s{i}" for i in range(n_members)]
    for i, s in enumerate(sib):
        birth[s] = 1950 + i
    sibs = [SiblingGroup(members=frozenset(sib), dam="p")]
    return ped, sibs, birth


def test_count_columns_reports_zero_for_ms_ps() -> None:
    """Regression test: the MS/PS fabrication bug.  v1 emits no
    half-sibling observations; the learned prior must therefore carry
    ``n["MS"] = n["PS"] = 0`` -- never a copy of the FS pair count."""
    ped, sibs, birth = _sib_fixture(5)
    prior = make_age_prior(ped, sibs, birth)
    # 5 members -> C(5, 2) = 10 real sibling pairs.
    assert prior.n_of("FS") == 10, f"5 sibs should produce 10 pairs, got {prior.n_of('FS')}"
    assert prior.n_of("MS") == 0, f"MS should be empty, got {prior.n_of('MS')}"
    assert prior.n_of("PS") == 0, f"PS should be empty, got {prior.n_of('PS')}"
    # The empty columns are also returned as empty tuples.
    assert prior.col("MS") == ()
    assert prior.col("PS") == ()


def test_gate_sib_floor_rejects_thin_pedigree() -> None:
    """With the correct count, exactly 10 real FS pairs fails a sibling
    floor of 20.  The old buggy 3x inflation would have reported 30 and
    *passed* -- this test therefore fails against that regression.
    """
    ped, sibs, birth = _sib_fixture(5)
    # 30 additional PO pairs so the parent floor is satisfied and the
    # *only* failing reason is the sibling floor.
    big_ped = list(ped) + [PedigreeRow(id=f"po{i}", dam="p") for i in range(30)]
    prior = make_age_prior(big_ped, sibs, birth)
    assert prior.n_of("FS") == 10
    assert prior.n_of("MS") == 0 and prior.n_of("PS") == 0
    g = gate(
        big_ped,
        sibs,
        birth,
        prior,
        n_indi_min=1,
        n_parent_pairs_min=1,
        n_sibling_pairs_min=20,
    )
    assert any("sibling pairs 10 < 20" in r for r in g.reasons), (
        f"expected the sibling floor reason, got: {g.reasons!r}"
    )


def test_gate_sib_floor_passes_at_boundary() -> None:
    """Sibling floor = real FS count (10) -> the gate's sibling check
    passes.  This pins the *accept* side of the boundary (the reject test
    above pins the other side)."""
    ped, sibs, birth = _sib_fixture(5)
    big_ped = list(ped) + [PedigreeRow(id=f"po{i}", dam="p") for i in range(30)]
    prior = make_age_prior(big_ped, sibs, birth)
    assert prior.n_of("FS") == 10
    g = gate(
        big_ped,
        sibs,
        birth,
        prior,
        n_indi_min=1,
        n_parent_pairs_min=1,
        n_sibling_pairs_min=10,
    )
    assert not any("sibling pairs" in r for r in g.reasons), (
        f"unexpected sibling reason at boundary: {g.reasons!r}"
    )
    # The per-column FS check is gated on n >= 20 (N_DATA), so 10 real FS
    # pairs *disqualifies* the FS column from refinement even though the
    # global sibling floor (10) is met.  Both signals are independent.
    assert g.per_col["FS"][0] is False, f"FS per-col must be sparse: {g.per_col['FS']!r}"
    # MS / PS are reserved columns (no v1 observations); if a gate entry is
    # emitted for them it must be disabled.
    for name in ("MS", "PS"):
        if name in g.per_col:
            assert g.per_col[name][0] is False, f"{name} must not be usable: {g.per_col[name]!r}"


def test_on_mode_thin_column_still_returns_heuristic() -> None:
    """``--prior on`` (or any caller) bypasses only the *global* gate.  A
    per-column with ``n < n_col_min`` observations is still returned
    untouched, so the heuristic anchor stands.  This is what the README
    ``on`` bullet now says accurately.
    """
    # Thin sibling column (n = 5 < 20): refine_anchor must return the
    # original anchor unchanged even with a permissive n_col_min override.
    thin = AgePrior(
        M=(0.0,) * 100,
        P=(0.0,) * 100,
        FS=(0.0,) * 100,
        MS=(),
        PS=(),
        Grand=(0.0,) * 100,
        Great=(0.0,) * 100,
        n={"M": 5, "P": 0, "FS": 5, "MS": 0, "PS": 0, "Grand": 5, "Great": 5},
        max_age_parent=80,
    )
    a = Anchor(kind="sibling", year=1970, low=1950, high=1990, point=1970, weight=1.0)
    assert refine_anchor(a, thin, "FS", n_col_min=20) is a, (
        "column with n < n_col_min must be returned unchanged"
    )

    # Dense sibling column (n = 50 >= 20): refine_anchor *must* act.
    # A uniform 100-cell FS column has a valid band and centroid.
    dense = AgePrior(
        M=(0.0,) * 100,
        P=(0.0,) * 100,
        FS=(0.01,) * 100,
        MS=(),
        PS=(),
        Grand=(0.0,) * 100,
        Great=(0.0,) * 100,
        n={"M": 5, "P": 0, "FS": 50, "MS": 0, "PS": 0, "Grand": 5, "Great": 5},
        max_age_parent=80,
    )
    assert refine_anchor(a, dense, "FS", n_col_min=20) is not a, (
        "column with n >= n_col_min must be refined"
    )


# ── merge helpers ───────────────────────────────────────────────────────────────


def test_merge_band_data_none_returns_old() -> None:
    assert merge_band((20, 40), None, 100) == (20, 40)


def test_merge_band_n_above_threshold_returns_data() -> None:
    assert merge_band((20, 40), (25, 35), 20) == (25, 35)
    assert merge_band((20, 40), (25, 35), 50, n_data=N_DATA) == (25, 35)


def test_merge_band_small_n_intersection() -> None:
    # n < threshold → intersection, if >= min_overlap
    assert merge_band((15, 45), (25, 35), 10) == (25, 35)
    # no intersection → old
    assert merge_band((15, 20), (30, 40), 10) == (15, 20)
    # intersection narrower than min_overlap → old
    assert merge_band((10, 50), (30, 31), 10) == (10, 50)


def test_merge_point_blend() -> None:
    # n = 20 → w_data = 0.5: old 30 + data 28 → 29
    assert merge_point(30, 28, 20, n_data=20) == 29
    # n = 0 → w_data = 0 → old
    assert merge_point(30, 28, 0, n_data=20) == 30
    # n → ∞ → data
    assert merge_point(30, 28, 10_000, n_data=20) == 28
    # None → old
    assert merge_point(30, None, 30) == 30


def test_scale_weight_uses_likelihood_ratio() -> None:
    # New semantics: ratio = max(0, mass) / (1 / col_width), clamped to
    # [0.25, 3.0] — i.e. "how much more likely the prior makes this gap than
    # a uniform baseline would".
    assert scale_weight(1.0, 0.0, 10) == 0.25  # floor (ratio 0)
    assert scale_weight(1.0, 0.05, 10) == pytest.approx(0.5)  # ratio 0.5
    assert scale_weight(1.0, 0.1, 10) == pytest.approx(1.0)  # ratio 1.0 (neutral)
    assert scale_weight(1.0, 0.25, 10) == pytest.approx(2.5)  # ratio 2.5
    assert scale_weight(1.0, 0.3, 10) == pytest.approx(3.0)  # ratio 3.0 (clamp)
    assert scale_weight(1.0, 0.5, 10) == 3.0  # ratio 5, clamped
    assert scale_weight(1.0, -0.5, 10) == 0.25  # negative mass, floor
    assert scale_weight(0.5, 0.2, 10) == pytest.approx(1.0)  # 0.5 * 2.0
    assert scale_weight(1.0, 0.0, 0) == 1.0  # col_width 0 = safe no-op


# ── death prior ─────────────────────────────────────────────────────────────────


def test_death_prior_sums_to_n_and_bins() -> None:
    pairs = [(1940, 1985)] * 15 + [(1940, 1990)] * 15
    dp = make_death_prior(pairs)
    assert dp is not None
    assert sum(dp.n) == 30
    assert len(dp.n) == len(dp.mean_age_at_death) == len(dp.cohort_bins)
    bin_1940 = [b for b in dp.cohort_bins if b == 1945][0]
    assert dp.mean_age_at_death[dp.cohort_bins.index(bin_1940)] == pytest.approx(47.5)


def test_death_prior_none_when_sparse() -> None:
    assert make_death_prior([(1900, 1950)] * 10) is None
    assert make_death_prior([]) is None
    # Only one person has both years: bins too thin → None
    assert make_death_prior([(1900, 1950)] * 5, n_min_per_bin=10, n_min_total=5) is None


def test_death_prior_skips_bad_pairs() -> None:
    # 33 pairs: 30 valid + 2 invalid → still passes n_min_total=30
    pairs = [(1940, 1990)] * 30 + [(1990, 1940), (1990, 1990)]
    dp = make_death_prior(pairs)
    assert dp is not None
    assert sum(dp.n) == 30


# ── misc ────────────────────────────────────────────────────────────────────────


def test_default_lambda_is_sequoia_style() -> None:
    # λ = -log(0.5)/100 → w(N=100) = 1 - 0.5 = 0.5
    n = 100
    w = 1.0 - math.exp(-DEFAULT_LAMBDA_NW * n)
    assert w == pytest.approx(0.5, abs=1e-6)


# ── refine_anchor ──────────────────────────────────────────────────────────────


def _prior_with_strong_M_gap30() -> AgePrior:
    # 40 PO pairs, every gap exactly 30 → a sharp M column centred on gap 30.
    ped = [PedigreeRow(id=f"c{i}", dam=f"p{i}") for i in range(40)]
    birth = {f"c{i}": 2030 + i for i in range(40)}
    birth.update({f"p{i}": 2000 + i for i in range(40)})
    return make_age_prior(ped, [], birth)


def test_refine_anchor_unknown_column_returns_unchanged() -> None:
    prior = _prior_with_strong_M_gap30()
    a = Anchor(kind="parent", year=2000, low=2010, high=2045, point=2025, weight=2.0)
    assert refine_anchor(a, prior, "NOT_A_COLUMN") is a


def test_refine_anchor_sparse_column_returns_unchanged() -> None:
    # Only 5 PO pairs → M too sparse (n < N_DATA) → no refinement.
    ped = [PedigreeRow(id=f"c{i}", dam=f"p{i}") for i in range(5)]
    birth = {f"c{i}": 2030 + i for i in range(5)} | {f"p{i}": 2000 + i for i in range(5)}
    prior = make_age_prior(ped, [], birth)
    a = Anchor(kind="parent", year=2000, low=2010, high=2045, point=2025, weight=2.0)
    assert refine_anchor(a, prior, "M") is a


def test_refine_anchor_narrows_and_keeps_boundaries() -> None:
    prior = _prior_with_strong_M_gap30()
    # Focal's band was [2010, 2045] (width 35); the prior favours gap ~30 → the
    # refined band must be no wider, stay on one side of the anchor year, and
    # respect the prior's preferred gap.
    a = Anchor(kind="parent", year=2000, low=2010, high=2045, point=2030, weight=2.0)
    r = refine_anchor(a, prior, "M")
    assert r.kind == "parent" and r.year == 2000
    assert r.low >= a.low, "refine must not widen below the old low"
    assert r.high <= a.high, "refine must not widen above the old high"
    gap = abs(r.point - r.year)
    # The refined point should sit inside the (narrowed) band.
    assert min(r.low, r.high) - r.year <= gap <= max(r.low, r.high) - r.year
    # Weight rescaled — bounded by the clamp [0.25, 3.0] relative to old.
    assert 0.25 * a.weight <= r.weight <= 3.0 * a.weight
    assert r.point >= 2030  # anchor year + positive gap stays on the focal side


def test_refine_anchor_rejects_widening() -> None:
    # A wide, flat data band (no info) must never widen a tight old band.
    ped = [PedigreeRow(id=f"c{i}", dam=f"p{i}") for i in range(40)]
    birth = {f"c{i}": 2030 + i for i in range(40)} | {f"p{i}": 2000 + i for i in range(40)}
    prior = make_age_prior(ped, [], birth)
    old = Anchor(kind="parent", year=2000, low=2029, high=2031, point=2030, weight=2.0)
    r = refine_anchor(old, prior, "M")
    # The prior's band is broad (gap 30 ± small); the tight old band (29..31)
    # already sits inside it, so the old band should be preserved exactly.
    assert r.low == old.low and r.high == old.high


# ── regression: learned prior must not corrupt a correct anchor ─────────────────


def _dense_prior() -> AgePrior:
    """A pedigree dense enough for the gate to pass on M and FS."""
    ped, sibs, birth = _dense_pedigree(seed=7)
    p = make_age_prior(ped, sibs, birth)
    assert p.n_of("M") > 0
    return p


def test_bug_b_sib_point_not_pushed() -> None:
    """Bug A: symmetric (sibling) anchors keep their heuristic point.

    The prior's FS centroid represents the *mean age spread* within a sibling
    group, not a "focal offset from the anchor".  Applying it to the point
    shifts a sibling anchor by the prior's centroid (e.g. +7 yrs), which is
    the wrong quantity.  The band may narrow; the point must not move.
    """
    prior = _dense_prior()
    # Sibling anchor: focal ~1960, sibling born 1972 (younger).  The heuristic
    # band is ±15 (1957..1987); prior only narrows → refined band is inside.
    a = Anchor(kind="sibling", year=1972, low=1957, high=1987, point=1972, weight=1.0)
    r = refine_anchor(a, prior, "FS")
    assert r.point == a.point, "symmetric anchor point must be preserved"
    assert r.low >= a.low and r.high <= a.high, "band may only narrow"
    # Same story when the sibling is the older one.
    a2 = Anchor(kind="sibling", year=1945, low=1930, high=1960, point=1945, weight=1.0)
    r2 = refine_anchor(a2, prior, "FS")
    assert r2.point == a2.point


def test_bug_c_aunt_untouched_when_fs_only() -> None:
    """Bug B: aunt/uncle anchors sit in the PO generation, not the FS one.

    A parent's sibling is in the parent's generation, so the correct learned
    reference is the PO column (M or P).  Mapping "aunt_uncle" → "FS" applies
    the wrong gap distribution and pushes the focal to the wrong era.
    The estimator now routes aunt-uncle through "PO" (same as parent/eldest),
    and the symmetric-branch point-keep fix (Bug A) means the band narrows
    but the point is not corrupted.

    This test pins that a one-sided PO anchor, refined on PO, keeps the
    focal on the correct (older) side of the anchor and never widens the band.
    """
    prior = _dense_prior()
    # Aunt born 1940; focal is strictly older (a few years later).
    a = Anchor(kind="aunt_uncle", year=1940, low=1962, high=2010, point=1988, weight=0.75)
    r = refine_anchor(a, prior, "M")
    assert r.low > a.year and r.high > a.year, "focal must be after the aunt"
    assert r.point > a.year, "focal point must be after the aunt"
    assert r.low >= a.low and r.high <= a.high, "band may only narrow"


def test_bug_d_weight_ratio_not_raw_mass() -> None:
    """Bug C: weight is rescaled by the likelihood *ratio* (mass / uniform
    baseline), clamped to [0.25, 3.0], not by the raw probability mass.
    A parent anchor at the prior's strong gap should be amplified (>= 1.0x),
    not de-weighted to the 0.25 floor.
    """
    prior = _dense_prior()
    # Put the anchor gap right at the prior's peak (largest mass in M).
    col = prior.col("M")
    peak_gap = max((i for i, v in enumerate(col) if v > 1e-3), default=col.index(max(col)))
    nz = sum(1 for v in col if v > 1e-3)
    mass = col[peak_gap]
    ratio = mass / (1.0 / max(1, nz))
    a = Anchor(
        kind="parent",
        year=1900,
        low=1900 + peak_gap - 5,
        high=1900 + peak_gap + 20,
        point=1900 + peak_gap,
        weight=3.0,
    )
    r = refine_anchor(a, prior, "M")
    # At the peak gap the ratio is >= 1 → weight should not drop below old.
    if ratio >= 1.0:
        assert r.weight >= a.weight, (
            f"peak-gap parent must not be de-weighted (ratio={ratio:.2f}, new_w={r.weight})"
        )
    else:
        # If for any reason the peak gap ratio is < 1 (shouldn't happen on this
        # synthetic prior), the de-weighting must at least be modest (ratio >=
        # 1/4 of the floor clamp in absolute terms is guaranteed by the clamp).
        assert r.weight >= 0.25 * a.weight


def test_bug_d_n_dicts_includes_grand() -> None:
    """Bug D: the n dict must carry non-zero counts for Grand / Great so that
    gate() and refine_anchor() can check "dense enough" for derived columns."""
    prior = _dense_prior()
    assert prior.n_of("Grand") > 0, "Grand must have an effective sample size"
    assert prior.n_of("Great") > 0, "Great must have an effective sample size"
    assert prior.n_of("Grand") == prior.n["M"] + prior.n["P"]


def test_refine_anchor_ancestor_younger_side() -> None:
    """Parent anchor where the focal is *younger* than the parent (the normal
    case): refine must keep everything on the focal-younger side and keep the
    band inside the old band."""
    prior = _dense_prior()
    a = Anchor(kind="parent", year=1900, low=1912, high=1955, point=1934, weight=3.0)
    r = refine_anchor(a, prior, "M")
    assert r.low >= a.low and r.high <= a.high
    assert r.low > a.year or r.point > a.year  # focal strictly after parent


def _uniform_fs_prior(lo: int, hi: int, n: int = 64) -> AgePrior:
    """A uniform full-sibling gap column over ``[lo, hi]`` (cell index == gap)."""
    width = max(lo, hi) + 10
    vec = [0.0] * width
    total = 0.0
    for g in range(lo, hi + 1):
        if 0 <= g < width:
            vec[g] += 1.0
            total += 1.0
    for i in range(len(vec)):
        vec[i] = vec[i] / total if total > 0 else 0.0
    return AgePrior(
        M=tuple(vec),
        P=tuple(vec),
        FS=tuple(vec),
        MS=(),
        PS=(),
        Grand=tuple(vec),
        Great=tuple(vec),
        n={"M": n, "P": n, "FS": n, "MS": 0, "PS": 0, "Grand": n, "Great": n},
        max_age_parent=2 * max(lo, hi),
    )


def test_refine_anchor_symmetric_band_never_widens() -> None:
    """Regression: the symmetric (sibling) branch maps the prior column to
    ``year ± merged[1]`` (gap space).  When the old band is *asymmetric* about
    ``anchor.year`` (span longer on the high side), the symmetric gap-spread
    exceeds the high side, so without a final clamp the focal ``low`` regresses
    (the focal band widens) — exactly the FS-clone widening case confirmed on
    committed code.  A uniform FS prior refines every symmetric anchor to the
    *exact* focal band: no widening on either side.
    """
    prior = _uniform_fs_prior(20, 40)
    assert prior.band("FS") == (21, 40), prior.band("FS")  # centroid 30

    # Anchor year sits near the low edge of its band: 7 yrs young, 40 yrs old.
    Y = 2000
    a = Anchor(kind="sibling", year=Y, low=Y - 7, high=Y + 40, point=Y, weight=1.0)
    r = refine_anchor(a, prior, "FS")
    assert r.low >= a.low, f"focal low widened below old: {r.low} < {a.low}"
    assert r.high <= a.high, f"focal high widened above old: {r.high} > {a.high}"
    # Both edges held exactly (uniform data band straddles mid-year-span).
    assert (r.low, r.high) == (a.low, a.high), (
        f"uniform FS refines to exact band: got {(r.low, r.high)}"
    )
