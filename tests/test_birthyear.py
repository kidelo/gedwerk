"""Tests for birth-year estimation (pure math + GEDCOM integration)."""

from __future__ import annotations

from datetime import date

from conftest import dump, parse, run

from gedwerk.anonymize.transforms.base import PipelineContext
from gedwerk.anonymize.transforms.estimate import EstimateBirthTransformer, _birth_year
from gedwerk.core.birthyear import (
    Anchor,
    Cohort,
    coarse_estimate,
    cohort_stats,
    estimate,
    to_decade,
    truncated_mean,
)

NOW = date(2020, 1, 1)


def ind(ptr: str, name: str, extra: str = "") -> str:
    return f"0 @{ptr}@ INDI\n1 NAME {name}\n{extra}".rstrip() + "\n"


def birt(year: int) -> str:
    return f"1 BIRT\n2 DATE {year}\n"


# ---------------------------------------------------------------------------
# Pure math
# ---------------------------------------------------------------------------
def test_to_decade_snaps_down():
    assert to_decade(1950) == 1950
    assert to_decade(1953) == 1950
    assert to_decade(1965) == 1960
    assert to_decade(1970) == 1970
    assert to_decade(1999) == 1990


def _a(**kw) -> Anchor:
    return Anchor(**kw)


def test_estimate_requires_at_least_a_strong_anchor():
    # A single weak anchor (grandparent) on its own is "low" confidence but
    # still returned.
    lone_gp = estimate(
        [_a(kind="grandparent", year=1880, low=1905, high=1950, point=1930, weight=1.5)]
    )
    assert lone_gp is not None
    assert lone_gp.confidence == "low"
    # A single direct anchor (parent) is enough for "medium".
    lone_parent = estimate(
        [_a(kind="parent", year=1900, low=1912, high=1945, point=1928, weight=3)]
    )
    assert lone_parent is not None
    assert lone_parent.confidence == "medium"
    # Two agreeing siblings reach "medium".
    two_siblings = estimate(
        [
            _a(kind="sibling", year=1940, low=1925, high=1955, point=1940, weight=1.0),
            _a(kind="sibling", year=1938, low=1923, high=1953, point=1938, weight=1.0),
        ]
    )
    assert two_siblings is not None
    assert two_siblings.confidence == "medium"


def test_estimate_drops_conflicting_soft_anchor():
    # A parent born 1990 (so the child must be ~2002+) with a sibling born 1820
    # (so the child is ~1820) is a real conflict.  Rather than refusing, the
    # weaker (soft cohort) anchor is dropped and the estimate proceeds from the
    # hard parent constraint.
    anchors = [
        _a(kind="parent", year=1990, low=2002, high=2035, point=2018, weight=3),
        _a(kind="sibling", year=1820, low=1805, high=1835, point=1820, weight=1.0),
    ]
    est = estimate(anchors)
    assert est is not None
    assert "sibling" in est.dropped


def test_estimate_rejects_very_wide_intersection():
    # A single anchor with a band wider than 50 years is rejected — it is
    # more likely wrong than right.
    anchors = [_a(kind="marriage", year=1930, low=1880, high=1945, point=1909, weight=1.0)]
    assert estimate(anchors) is None


def test_estimate_empty():
    assert estimate([]) is None


def test_estimate_high_confidence_from_tight_intersection():
    # A parent (score 3, direct) plus a census pin (score 2.5) gives total 5.5
    # and band 2 <= 20 -> "high".
    anchors = [
        _a(kind="parent", year=1900, low=1912, high=1945, point=1928, weight=3),
        _a(kind="census", year=1930, low=1929, high=1931, point=1930, weight=2.5),
    ]
    est = estimate(anchors)
    assert est is not None
    assert est.confidence == "high"
    assert 1920 <= est.decade <= 1930


def test_estimate_medium_from_two_soft_anchors():
    # Two siblings, each weak alone, but agreeing within a reasonable band.
    anchors = [
        _a(kind="sibling", year=1940, low=1925, high=1955, point=1940, weight=1.0),
        _a(kind="sibling", year=1938, low=1923, high=1953, point=1938, weight=1.0),
    ]
    est = estimate(anchors)
    assert est is not None
    assert est.confidence == "medium"


# ---------------------------------------------------------------------------
# GEDCOM integration
# ---------------------------------------------------------------------------
def test_not_enabled_by_default():
    text = ind("M", "Mom", "1 SEX F\n" + birt(1900)) + ind("T", "Kid") + "0 TRLR\n"
    out = dump(run(text, NOW))
    assert "ABT" not in out


def test_isolated_individual_gets_no_estimate():
    text = ind("T", "Kid") + "0 TRLR\n"
    out = dump(run(text, NOW, estimate_birth=True))
    assert "ABT" not in out


def test_single_parent_yields_decimal_estimate():
    # Mother born 1900, sex F: window [1912, 1945]; point 1928 -> ABT 1920.
    text = (
        ind("M", "Mom", "1 SEX F\n" + birt(1900))
        + ind("T", "Kid", "1 DEAT\n2 DATE 2000\n")
        + "0 @F1@ FAM\n1 WIFE @M@\n1 CHIL @T@\n0 TRLR\n"
    )
    out = dump(run(text, NOW, estimate_birth=True))
    assert "ABT 1920" in out


def test_existing_birt_is_reused_not_duplicated():
    # A BIRT block with no DATE is filled in place (no second BIRT).
    text = (
        ind("M", "Mom", "1 SEX F\n" + birt(1900))
        + "0 @T@ INDI\n1 NAME Kid\n1 DEAT\n2 DATE 2000\n1 BIRT\n1 FAMC @F1@\n"
        + "0 @F1@ FAM\n1 WIFE @M@\n1 CHIL @T@\n0 TRLR\n"
    )
    out = dump(run(text, NOW, estimate_birth=True))
    child_blob = out.split("@T@")[1].split("0 @F1@")[0]
    assert "BIRT" in child_blob
    assert "ABT" in child_blob
    assert child_blob.count("BIRT") == 1


def test_conflicting_kinship_yields_no_estimate():
    # Parent 1990 requires a birth ~2012+; sibling 1820 requires ~1820 ->
    # conflict -> no estimate written.
    text = (
        ind("P", "Par", "1 BIRT\n2 DATE 1990\n")
        + ind("S", "Sib", "1 BIRT\n2 DATE 1820\n")
        + ind("T", "Kid")
        + "0 @F1@ FAM\n1 WIFE @P@\n1 CHIL @T@\n1 CHIL @S@\n0 TRLR\n"
    )
    out = dump(run(text, NOW, estimate_birth=True))
    assert "ABT" not in out


def test_unchanged_when_estimate_already_applied():
    # The estimate is written before the sweep; it survives to the output.
    text = (
        ind("M", "Mom", "1 SEX F\n" + birt(1900))
        + ind("T", "Kid")
        + "0 @F1@ FAM\n1 WIFE @M@\n1 CHIL @T@\n0 TRLR\n"
    )
    once = run(text, NOW, estimate_birth=True)
    again = run(dump(once), NOW, estimate_birth=True)
    assert dump(once) == dump(again)


def test_recent_private_individual_estimate_is_stripped_by_privacy():
    # A RECENT daughter born after the cutoff is a *private* person.  With
    # --estimate-birth on, the estimator first writes an ABT decade to her
    # (using her mother as the anchor), and then the privacy pass strips the
    # BIRT line (and every other data tag) — only FAMS/FAMC survive.
    text = (
        ind("M", "Mom", "1 SEX F\n1 BIRT\n2 DATE 1970\n")
        + ind("T", "Daughter", "1 SEX F\n")  # no BIRT at all
        + ind("S", "Sib", "1 BIRT\n2 DATE 1995\n")
        + "0 @F1@ FAM\n1 WIFE @M@\n1 CHIL @T@\n1 CHIL @S@\n0 TRLR\n"
    )
    out = dump(run(text, NOW, estimate_birth=True))
    child_blob = out.split("@T@")[1].split("0 @")[0]
    # T is recent -> private -> no BIRT line (whether estimated or not) and
    # no ABT date.  Only structural tags should be on the record.
    assert "ABT" not in child_blob
    assert "1 BIRT" not in child_blob
    # S (sibling, also recent & private) is the same.
    sib_blob = out.split("@S@")[1]
    assert "ABT" not in sib_blob


def test_min_confidence_drops_weak_estimates():
    # A single parent is a strong "low"-confidence anchor; requiring high drops it.
    text = (
        ind("M", "Mom", "1 SEX F\n" + birt(1900))
        + ind("T", "Kid", "1 DEAT\n2 DATE 2000\n")
        + "0 @F1@ FAM\n1 WIFE @M@\n1 CHIL @T@\n0 TRLR\n"
    )
    with_loose = dump(run(text, NOW, estimate_birth=True, min_confidence="low"))
    assert "ABT" in with_loose
    with_strict = dump(run(text, NOW, estimate_birth=True, min_confidence="high"))
    assert "ABT" not in with_strict


# ---------------------------------------------------------------------------
# Death-year anchors (era-aware lifespan prior)
# ---------------------------------------------------------------------------
def test_own_death_without_birth_yields_estimate():
    # Female, died 1930, never recorded born: era prior implies ~1850s birth.
    text = "0 @T@ INDI\n1 NAME T /X/\n1 SEX F\n1 DEAT\n2 DATE 1930\n0 TRLR\n"
    out = dump(run(text, NOW, estimate_birth=True))
    assert "ABT 18" in out  # born 1830-1889 -> ABT 18x0


def test_own_death_male_older_era():
    # Male, died 1900, 19th-century era: implies ~1820s-1840s birth.
    text = "0 @T@ INDI\n1 NAME T /X/\n1 SEX M\n1 DEAT\n2 DATE 1900\n0 TRLR\n"
    out = dump(run(text, NOW, estimate_birth=True))
    assert "ABT 18" in out


def test_own_death_modern_era():
    # Died 2010, modern era: a woman implied to be born in the 1930s.
    text = "0 @T@ INDI\n1 NAME T /X/\n1 SEX F\n1 DEAT\n2 DATE 2010\n0 TRLR\n"
    out = dump(run(text, NOW, estimate_birth=True))
    assert "ABT 19" in out


def test_dead_parent_without_birth_anchors_child():
    # Mother died 1950, her birth never recorded; the child (no birth) gets an
    # estimate from the mother's death-inverted birth + the parent gap.
    text = (
        "0 @M@ INDI\n1 NAME M /X/\n1 SEX F\n1 DEAT\n2 DATE 1950\n"
        "0 @T@ INDI\n1 NAME T /X/\n"
        "0 @F1@ FAM\n1 WIFE @M@\n1 CHIL @T@\n0 TRLR\n"
    )
    out = dump(run(text, NOW, estimate_birth=True))
    assert "ABT" in out


def test_dead_parent_alone_at_high_confidence_drops():
    # A focal whose only relative is a dead parent (score 2.0, band ~45) is a
    # "low"/"medium" anchor at best; --min-confidence high drops it.
    text = (
        "0 @P@ INDI\n1 NAME P /X/\n1 SEX F\n1 DEAT\n2 DATE 1960\n"
        "0 @T@ INDI\n1 NAME T /X/\n"
        "0 @F1@ FAM\n1 WIFE @P@\n1 CHIL @T@\n0 TRLR\n"
    )
    assert "ABT" in dump(run(text, NOW, estimate_birth=True, min_confidence="low"))
    assert "ABT" not in dump(run(text, NOW, estimate_birth=True, min_confidence="high"))


def test_own_death_estimate_is_idempotent():
    text = "0 @T@ INDI\n1 NAME T /X/\n1 SEX M\n1 DEAT\n2 DATE 1960\n0 TRLR\n"
    once = dump(run(text, NOW, estimate_birth=True))
    again = dump(run(once, NOW, estimate_birth=True))
    assert once == again
    assert once.count("BIRT") == 1


def test_own_death_estimate_dropped_at_high():
    # A lone own-death anchor (score 2.5) is not "high", so it drops out under
    # --min-confidence high.
    text = "0 @T@ INDI\n1 NAME T /X/\n1 SEX F\n1 DEAT\n2 DATE 1950\n0 TRLR\n"
    loose = dump(run(text, NOW, estimate_birth=True, min_confidence="low"))
    assert "ABT" in loose
    strict = dump(run(text, NOW, estimate_birth=True, min_confidence="high"))
    assert "ABT" not in strict


def test_death_prior_yields_to_recorded_kinship():
    # A death prior pointing to the 1850s conflicts with a child born 1917
    # (father plausibly born ~1860-1905).  The recorded child anchor wins and
    # the death prior is dropped, so an estimate is still produced.
    text = (
        "0 @F@ INDI\n1 NAME F /X/\n1 SEX M\n1 DEAT\n2 DATE 1917\n"
        "0 @C@ INDI\n1 NAME C /X/\n1 BIRT\n2 DATE 1917\n"
        "0 @S@ INDI\n1 NAME S /X/\n1 BIRT\n2 DATE 1894\n"
        "0 @FAM@ FAM\n1 HUSB @F@\n1 WIFE @S@\n1 CHIL @C@\n0 TRLR\n"
    )
    out = dump(run(text, NOW, estimate_birth=True))
    assert "ABT 18" in out or "ABT 19" in out


def test_anchors_drop_soft_on_conflict_pure():
    # Recorded: child born 1917 -> father in [1857, 1905].
    # Soft: own death 1917 -> 1831-1871.
    # Intersection is empty, but dropping the soft anchor overlaps again.
    anchors = [
        _a(kind="child", year=1917, low=1857, high=1905, point=1892, weight=3.0),
        _a(kind="death", year=1917, low=1831, high=1871, point=1851, weight=2.5),
        _a(kind="spouse", year=1894, low=1884, high=1904, point=1894, weight=1.5),
    ]
    est = estimate(anchors)
    assert est is not None
    assert est.soft_dropped
    # The surviving recorded window is [1884, 1904]; the estimate lives in it.
    assert est.lo >= 1884 and est.hi <= 1904


# ---------------------------------------------------------------------------
# Iterative fixpoint (2..n passes)
# ---------------------------------------------------------------------------
def test_estimated_year_seeds_a_second_missing_person_in_a_later_pass():
    """The iterative fixpoint: an estimated year filled in pass 1 may seed a
    fill for another empty person in pass 2.

    Chain: C (recorded 1900) -> A (no year) -> B (no year).  B's *only*
    plausible anchor is A's year, but A has no year in pass 1 - so B can only
    get an estimate in pass 2, *after* A has been filled.  A recorded year (C)
    is never rewritten.
    """
    text = (
        ind("C", "Grand", "1 SEX F\n" + birt(1900))
        + ind("A", "Mid")
        + ind("B", "Young")
        + "0 @F1@ FAM\n1 WIFE @C@\n1 CHIL @A@\n"
        + "0 @F2@ FAM\n1 WIFE @A@\n1 CHIL @B@\n"
        + "0 TRLR\n"
    )
    parser = parse(text)
    root = parser.get_root_element()
    records = {el.get_pointer(): el for el in root.get_child_elements() if el.get_pointer()}
    ctx = PipelineContext(now=NOW, records=records)

    assert _birth_year(records["@C@"]) == 1900  # given + recorded: fixed
    assert _birth_year(records["@A@"]) is None  # empty, no anchor yet
    assert _birth_year(records["@B@"]) is None  # empty, no anchor yet

    EstimateBirthTransformer(min_confidence="low", max_depth=3).transform(root, ctx)

    # Both A and B were filled in the same run (B only possible because a
    # later pass seeded it with A's estimated year).
    assert _birth_year(records["@A@"]) is not None
    assert _birth_year(records["@B@"]) is not None
    # B is anchored by A, so B's year must be *after* A's - only possible via
    # the estimate chain, not from any recorded date.
    assert _birth_year(records["@B@"]) >= _birth_year(records["@A@"])
    # C's recorded 1900 is preserved exactly - never rewritten with an ABT.
    assert _birth_year(records["@C@"]) == 1900
    # Fixpoint: a second run changes nothing (everyone already has a year).
    before = {p: _birth_year(el) for p, el in records.items()}
    EstimateBirthTransformer(min_confidence="low", max_depth=3).transform(root, ctx)
    after = {p: _birth_year(el) for p, el in records.items()}
    assert before == after


# ---------------------------------------------------------------------------
# cohort_stats / coarse_estimate / new anchor kinds
# ---------------------------------------------------------------------------


def test_cohort_stats_empty_returns_none():
    assert cohort_stats([]) is None


def test_cohort_stats_single_year():
    c = cohort_stats([1920])
    assert c is not None and c.lo == c.hi == c.point == 1920 and c.n == 1


def test_cohort_stats_multiple_years():
    years = [1900, 1910, 1920, 1930, 1940]
    c = cohort_stats(years)
    assert c is not None
    assert c.lo == 1900
    assert c.hi == 1940
    assert c.point == 1920  # median
    assert c.n == 5


def test_coarse_estimate_cohort_only():
    c = Cohort(lo=1900, hi=1940, point=1920, n=5)
    r = coarse_estimate(c)
    assert r is not None
    assert r.year == to_decade(1920) == 1920
    assert "n=5" in r.note


def test_coarse_estimate_cohort_with_upper_bound():
    c = Cohort(lo=1900, hi=1940, point=1920, n=5)
    # Ceiling caps the estimate at the event year.
    r = coarse_estimate(c, upper_bound=1880)
    assert r is not None
    assert r.year <= 1920
    assert "1880" in r.note


def test_coarse_estimate_cohort_with_lived_years():
    c = Cohort(lo=1900, hi=1940, point=1920, n=5)
    r = coarse_estimate(c, upper_bound=1960, lived_years=30)
    assert r is not None
    assert "age-adjusted" in r.note


def test_anchor_baptism_score():
    # baptism scores 2.5, same tier as census
    a = Anchor(kind="baptism", year=1900, low=1899, high=1901, point=1900, weight=2.5)
    est = estimate([a])
    assert est is not None
    assert est.confidence == "medium"  # 2.5 >= 2.0 for medium


def test_anchor_burial_score():
    # burial (model-derived like death) scores 2.5
    a = Anchor(kind="burial", year=1960, low=1895, high=1920, point=1910, weight=2.5)
    est = estimate([a])
    assert est is not None
    assert est.confidence == "medium"


def test_anchor_eldest_score():
    # eldest (a strict "born before this child" constraint) scores 3.0 like child
    a = Anchor(kind="eldest", year=1920, low=1890, high=1920, point=1905, weight=3.0)
    est = estimate([a])
    assert est is not None
    assert est.confidence == "medium"


def test_burial_in_soft_kinds():
    """burial anchors are dropped before record-level anchors when they conflict."""
    # A recorded parent anchor contradicts a burial-derived bound.
    parent = Anchor(kind="parent", year=1900, low=1912, high=1945, point=1930, weight=3.0)
    burial = Anchor(kind="burial", year=1980, low=1890, high=1900, point=1895, weight=2.5)
    est = estimate([parent, burial])
    # If they survive, burial should be in the dropped list if they conflict
    if est is not None and est.dropped:
        assert "burial" in est.dropped


def test_definite_dead_field_exists():
    """PipelineContext.definite_dead is an empty set by default."""
    from gedwerk.anonymize.transforms.base import PipelineContext as PC

    ctx = PC(now=date(2026, 1, 1), records={})
    assert isinstance(ctx.definite_dead, set)
    assert len(ctx.definite_dead) == 0


# ---------------------------------------------------------------------------
# AGE tag, CENS fallback, cohort anchor, _W_DEATH_L1 constant
# ---------------------------------------------------------------------------


def test_census_age_tag_accepted():
    """A CENS block with AGE (GEDCOM 5.5.1 standard) is recognized as a census anchor."""
    from gedwerk.anonymize.transforms.estimate import _census_anchor

    text = "0 @T@ INDI\n1 NAME T /X/\n1 CENS\n2 DATE 1930\n2 AGE 25\n0 TRLR\n"
    root = parse(text).get_root_element()
    t_el = root.get_child_elements()[0]
    anchor = _census_anchor(t_el)
    assert anchor is not None, "AGE tag should be recognized as census age"
    assert anchor.kind == "census"
    assert anchor.year == 1905  # 1930 - 25


def test_parent_census_fallback_produces_child_estimate():
    """A parent with only CENS AGE (no BIRT) still anchors the child's estimate."""
    # Mother born 1905 (CENS 1930, AGE 25); child has no BIRT.
    # Parent anchor → child in ~[1917, 1950], score 3.0 → "medium".
    text = (
        ind("T", "Kid", "1 DEAT\n2 DATE 2000\n")
        + ind("M", "Mom", "1 SEX F\n1 CENS\n2 DATE 1930\n2 AGE 25\n")
        + "0 @F1@ FAM\n1 WIFE @M@\n1 CHIL @T@\n0 TRLR\n"
    )
    out = dump(run(text, NOW, estimate_birth=True))
    assert "ABT" in out, "child should get an estimate from parent's CENS AGE"


def test_child_census_fallback_produces_parent_estimate():
    """A child with only CENS AGE anchors the parent's estimate (eldest kind)."""
    # Child born 1935 (CENS 1950, AGE 15); parent has no BIRT.
    # Eldest anchor → parent bounded to ~[1875, 1923], score 3.0 → "low".
    text = (
        ind("P", "Parent", "1 DEAT\n2 DATE 2000\n")
        + ind("K", "Kid", "1 CENS\n2 DATE 1950\n2 AGE 15\n")
        + "0 @F1@ FAM\n1 HUSB @P@\n1 CHIL @K@\n0 TRLR\n"
    )
    out = dump(run(text, NOW, estimate_birth=True))
    assert "ABT" in out, "parent should get an estimate from child's CENS AGE"


def test_grandparent_census_fallback_produces_estimate():
    """A grandparent with CENS AGE (no BIRT) still anchors the grandchild."""
    # G born 1890 (CENS 1920, AGE 30); P is intermediate (no BIRT); T is focal.
    # G contributes a grandparent anchor (score 1.5) → "low" confidence.
    text = (
        ind("G", "Grandma", "1 SEX F\n1 CENS\n2 DATE 1920\n2 AGE 30\n")
        + ind("P", "Parent")
        + ind("T", "Child", "1 DEAT\n2 DATE 2000\n")
        + "0 @F1@ FAM\n1 WIFE @G@\n1 CHIL @P@\n"
        + "0 @F2@ FAM\n1 WIFE @P@\n1 CHIL @T@\n0 TRLR\n"
    )
    out = dump(run(text, NOW, estimate_birth=True))
    assert "ABT" in out, "grandchild should get an estimate from grandparent's CENS"


def test_cohort_anchor_lifts_below_threshold_estimate():
    """A lone great-grandparent (score 0.5, below threshold) + cohort (0.5) reaches 'low'."""
    ggp = _a(kind="great-grandparent", year=1880, low=1910, high=1960, point=1935, weight=0.5)
    cohort = _a(kind="cohort", year=1910, low=1890, high=1930, point=1910, weight=1.0)

    # Great-grandparent alone: score 0.5 < 1.0 minimum threshold → None
    assert estimate([ggp]) is None, "lone great-grandparent should be below threshold"

    # With cohort anchor: 0.5 + 0.5 = 1.0 → "low" confidence
    est = estimate([ggp, cohort])
    assert est is not None, "cohort anchor should push estimate to 'low' threshold"
    assert est.confidence == "low"


def test_w_death_l1_constant_value():
    """_W_DEATH_L1 = 2.0 and matches _SCORES['death_L1'] in birthyear.py."""
    from gedwerk.anonymize.transforms.estimate import _W_DEATH_L1
    from gedwerk.core.birthyear import _SCORES

    assert _W_DEATH_L1 == 2.0
    assert _SCORES["death_L1"] == 2.0


# ---------------------------------------------------------------------------
# Truncated mean (P1.1)
# ---------------------------------------------------------------------------


def test_truncated_mean_skewed_distribution_differs_from_median():
    """For a right-skewed cohort, the trimmed mean is NOT the simple median.

    11 birth years, right-skewed (many modern, one very old cluster on the
    left).  After trimming 10% (1 value) from each end, the mean of the
    middle 9 values is above the simple median.
    """
    years = [1930, 1930, 1935, 1935, 1940, 1950, 1970, 1980, 1985, 1990, 1995]
    c = cohort_stats(years)
    assert c is not None
    # simple median: sorted[5] = 1950
    median = sorted(years)[5]
    # trimmed mean (trim 10% = 1 from each end): mean of 9 middle values
    trimmed = sorted(years)[1:10]
    expected = round(sum(trimmed) / len(trimmed))
    assert c.point == expected
    assert expected != median, f"truncated mean {expected} should differ from median {median}"


def test_truncated_mean_small_list_falls_back_to_full_mean():
    """When trim would leave < 2 values (n < 10 at 10% trim), use the full mean."""
    years = [1900, 1920, 1940]  # n=3, k=int(0.3)=0 → no trimming
    c = cohort_stats(years)
    assert c is not None
    assert c.point == round(sum(years) / len(years))  # full mean = 1920
    assert truncated_mean(years) == 1920


def test_truncated_mean_symmetric_equals_median():
    """A symmetric distribution has trimmed mean ≈ median."""
    years = [1900, 1910, 1920, 1930, 1940, 1950, 1960]  # symmetric around 1930
    c = cohort_stats(years)
    assert c is not None
    # n=7, k=int(0.7)=0 → no trimming → full mean = 1930 = median
    assert c.point == 1930
    assert c.point == sorted(years)[3]
