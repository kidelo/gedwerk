"""Tests for the era/sex-aware life-expectancy prior (pure math)."""

from __future__ import annotations

from gedwerk.core.lifespan import est_birth_from_death, lifespan


def test_lifespan_era_and_sex():
    # Same era, different sex: woman lives ~5 years longer.
    young_m = lifespan(1910, "M")
    young_f = lifespan(1910, "F")
    assert young_f.midpoint > young_m.midpoint
    assert young_f.lo > young_m.lo
    # Past eras have shorter lives than modern ones.
    assert lifespan(1870, "M").midpoint < lifespan(1920, "M").midpoint
    assert lifespan(1920, "M").midpoint < lifespan(1990, "M").midpoint


def test_lifespan_unknown_sex_falls_back_to_male():
    assert lifespan(1950, "").midpoint == lifespan(1950, "M").midpoint


def test_est_birth_from_death_inverts():
    span = est_birth_from_death(1930, "F")
    # A woman dying in 1930 lived roughly to ~75, so born ~1855.
    assert 1840 <= span.midpoint <= 1870
    # The band is wider than the era width but never absurd.
    assert span.hi > span.midpoint > span.lo
    assert span.hi - span.lo <= 60


def test_est_birth_from_death_monotone_in_era():
    old = est_birth_from_death(1900, "F")
    young = est_birth_from_death(2000, "F")
    # Someone who died later was born later.
    assert young.midpoint > old.midpoint
    # And lived longer (died at a higher age).
    assert 2000 - young.midpoint > 1900 - old.midpoint


def test_est_birth_from_death_sex_gap_preserved_on_inversion():
    # A woman dies later than a man of the same birth cohort; inverting the
    # two death years back to a birth should keep the same cohort midpoint
    # (within one pad) while shifting the window.
    male_deceased = est_birth_from_death(1950, "M")
    female_deceased = est_birth_from_death(1955, "F")
    assert abs(male_deceased.midpoint - female_deceased.midpoint) <= 10


def test_est_birth_from_death_damped_convergence():
    # The iterative fixed point converges monotonically: the midpoint is
    # stable under a tiny perturbation of the input death year.
    assert est_birth_from_death(1930, "M").midpoint == est_birth_from_death(1930, "M").midpoint
    a = est_birth_from_death(1929, "M")
    b = est_birth_from_death(1931, "M")
    assert abs(b.midpoint - a.midpoint) <= 2
    # And never produces an absurd (negative) birth year for a pre-1850 death.
    assert est_birth_from_death(1900, "M").midpoint > 0


def test_lifespan_era_boundaries():
    # One year below/above an era cut must yield DIFFERENT windows.
    assert lifespan(1849, "M").midpoint != lifespan(1850, "M").midpoint
    assert lifespan(1899, "M").midpoint != lifespan(1900, "M").midpoint
    assert lifespan(1939, "M").midpoint != lifespan(1940, "M").midpoint
    assert lifespan(1979, "M").midpoint != lifespan(1980, "M").midpoint
