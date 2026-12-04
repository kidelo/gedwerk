"""Era-aware life-expectancy priors (pure helpers, no GEDCOM, no I/O).

A recorded *death* year plus the person's sex and birth era narrow the
plausible age at death, which in turn bounds the birth year for someone whose
``BIRTH`` is missing.  The table was calibrated from two sources:

* calibrated pedigree data (median age at death per birth decade, cohorts
  with complete life spans, 1800s-1960s);
* the Destatis German cohort life tables (a-priori), which show a rising
  mean lifespan and a consistent ~5 year female advantage over 1920-2020.

Window shapes: wider in the past (more variance, shorter lives), tighter but
shifted up in the modern era.  When a death year is inverted to a birth bound
a small safety pad is added on each side (the era midpoint is a mean, not a
guarantee), so a lone recorded death yields a usable, slightly conservative
band.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Span:
    """A plausible window with a best-guess centre."""

    lo: int
    hi: int
    midpoint: int


# Each row: (birth_year_upper_bound, M lo, M hi, M midpoint, F midpoint)
# Female windows share the male window width (lo/hi +5) with a midpoint
# ~5 years higher, matching the sex gap in both the tree and the
# Destatis cohort tables.
_ERAS: tuple[tuple[int, int, int, int, int], ...] = (
    (1850, 40, 70, 55, 60),  # born < 1850
    (1900, 55, 85, 70, 75),  # born 1850-1899
    (1940, 60, 85, 72, 78),  # born 1900-1939
    (1980, 65, 90, 78, 83),  # born 1940-1979
    (9999, 70, 95, 80, 85),  # born >= 1980
)


def lifespan(birth_year: int, sex: str) -> Span:
    """Typical age-at-death window for a person born in *birth_year*.

    ``sex`` is the first character (``"M"``/``"F"``); unknown sex falls back
    to the male row.  Women get a +5 year midpoint but the same window shape.
    """
    for bound, lo, hi, m_mid, f_mid in _ERAS:
        if birth_year < bound:
            midpoint = f_mid if sex.strip().upper().startswith("F") else m_mid
            pad = midpoint - m_mid
            return Span(lo=lo + pad, hi=hi + pad, midpoint=midpoint)
    raise AssertionError("unreachable: era table covers all years")


def est_birth_from_death(death_year: int, sex: str, pad: int = 5) -> Span:
    """Invert a recorded death year to a plausible birth-year window.

    Solves ``birth = death - median_age_at_death(birth)`` with a damped
    fixed point (damping keeps it from oscillating across an era boundary).
    Returns a birth-year window of the era width plus ``pad`` on each side,
    centred on the solved birth year.
    """
    birth = float(death_year - 75)
    for _ in range(20):
        target = death_year - lifespan(int(round(birth)), sex).midpoint
        step = target - birth
        if abs(step) < 0.5:
            break
        birth += 0.5 * step
    birth = int(round(birth))
    span = lifespan(birth, sex)
    half = (span.hi - span.lo) // 2
    return Span(
        lo=birth - half - pad,
        hi=birth + half + pad,
        midpoint=birth,
    )
