"""Individual-level privacy transformers.

Runs before the family transformers.  Determines which individuals are private
and then strips all data tags from each private individual's record.

Goal: privatize anyone who is living **with high probability**, while keeping the
tree and its cross-references intact.  A person who, on the available evidence,
is (very likely) dead — i.e. at least 100 years old, or recorded as dead — is
kept.

Decision (per individual, in order):

* **Definitely dead** — own ``DEAT``/``BURI``, or a parent who died >100 years
  before ``now`` (``definite_dead``) → **kept**.
* **Soft-keep** (estimator only) — ``ctx.estimated_years`` gives a birth-year
  estimate that puts the person >= 100 years old against ``now`` → **kept**.
  The estimate is consulted only to *keep*: it never privatizes.
* **Rule 1 ("assume living")** — no death record and (no usable birth year, or
  age under 100) → **private**.
* **Rule 2 ("recent")** — usable birth year puts age under 75 → **private**,
  regardless of death status.
* otherwise → **kept**.

The estimator's birth-year estimate lives in :attr:`PipelineContext.estimated_years`
(a soft signal); it is *not* read off the record tree for the privacy arithmetic,
so a person is privatized only on recorded evidence.  It is additionally never
used to *classify someone private* — it can only help to keep them.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import TYPE_CHECKING

from ...core.dates import extract_year
from ...core.names import to_initials_parts
from .base import PipelineContext, Transformer

if TYPE_CHECKING:
    from gedcom.element.element import Element
    from gedcom.element.individual import IndividualElement

# Only these tags survive on a private INDI record.
_KEEP_TAGS = {"FAMS", "FAMC"}


def _soft_keep(
    individual: IndividualElement,
    now: date,
    estimated_years: Mapping[str, int],
) -> bool:
    """True when the estimator's soft estimate puts the person >= 100 years old.

    One-sided: a soft estimate can only *keep* a person.  It never privatizes,
    and it is only consulted when the estimator (``--estimate-birth``) produced
    a value for this pointer.
    """
    pointer = (individual.get_pointer() or "").upper()
    est = estimated_years.get(pointer)
    if est is None:
        return False
    return (now.year - est) >= 100


def _is_private_rule_1(
    individual: IndividualElement,
    now: date,
    estimated_years: Mapping[str, int],
) -> bool:
    """Rule 1: no death record and (no usable birth year or age under 100).

    A soft estimate (>= 100 old) keeps the person and short-circuits to False.
    """
    if _has_death(individual):
        return False
    if _soft_keep(individual, now, estimated_years):
        return False
    birth_year = _birth_year(individual)
    if birth_year is None:
        return True
    return (now.year - birth_year) < 100


def _is_private_rule_2(
    individual: IndividualElement,
    now: date,
    estimated_years: Mapping[str, int],
) -> bool:
    """Rule 2: birth year puts age under 75, regardless of death status.

    A soft estimate (>= 100 old) keeps the person and short-circuits to False.
    """
    if _soft_keep(individual, now, estimated_years):
        return False
    birth_year = _birth_year(individual)
    if birth_year is None:
        return False
    return (now.year - birth_year) < 75


def _birth_year(individual: IndividualElement) -> int | None:
    """Return the individual's birth year read off the record tree, or *None*.

    This is the *recorded* birth year (source data, and — once written — the
    estimator's ``ABT`` decade).  It participates in the ``< 100`` / ``< 75``
    arithmetic.  A person without a birth year is handled by the assume-living
    rule and by the soft-keep check in the rule functions.
    """
    for child in individual.get_child_elements():
        if child.get_tag() == "BIRT":
            for grandchild in child.get_child_elements():
                if grandchild.get_tag() == "DATE":
                    raw = (grandchild.get_value() or "").strip()
                    if raw:
                        return extract_year(raw)
    return None


def _has_death(individual: IndividualElement) -> bool:
    """True when the individual has a recorded death or burial on the tree."""
    return any(child.get_tag() in ("DEAT", "BURI") for child in individual.get_child_elements())


def _get_name_value(individual: IndividualElement) -> str:
    for child in individual.get_child_elements():
        if child.get_tag() == "NAME":
            value: str = child.get_value()
            value = value.strip()
            if value:
                return value
    return ""


def _get_name_subtags(name_el: Element) -> tuple[str, str]:
    """Return the first ``GIVN`` and ``SURN`` sub-line values of *name_el*.

    Either may be empty when the source NAME did not carry that sub-line.
    """
    givn = ""
    surn = ""
    for child in name_el.get_child_elements():
        tag = child.get_tag()
        if tag == "GIVN" and givn == "":
            givn = (child.get_value() or "").strip()
        elif tag == "SURN" and surn == "":
            surn = (child.get_value() or "").strip()
    return givn, surn


def _remove_child(individual: IndividualElement, child: Element) -> None:
    individual.get_child_elements().remove(child)


class IndividualTransformer(Transformer):
    """Decide privacy and anonymize each individual record."""

    def transform(self, root: Element, ctx: PipelineContext) -> None:
        estimates = ctx.estimated_years
        for child in list(root.get_child_elements()):
            if child.get_tag() != "INDI":
                continue
            pointer = child.get_pointer()
            # The sensitive sweep already ran; BURI may be gone, but the
            # pre-sweep definite_dead set keeps those individuals safe.
            if pointer in ctx.definite_dead:
                continue
            if _is_private_rule_1(child, ctx.now, estimates) or (
                _is_private_rule_2(child, ctx.now, estimates)
            ):
                ctx.private_individuals.add(pointer)
                self._strip_record(child)

    @staticmethod
    def _strip_record(individual: IndividualElement) -> None:
        """Remove every tag except FAMS/FAMC, then add a structured NAME.

        The new NAME keeps the GIVN/SURN structure of the original name: the
        ``GIVN`` and ``SURN`` sub-lines are initialised separately and the flat
        ``NAME`` value is their concatenation (``J.M.S.``), so a parser reading
        only ``GIVN`` or only ``NAME`` recovers the same initials.  When the
        source had no GIVN/SURN sub-lines, only the flat NAME is written.

        The record pointer is *not* embedded in the NAME here (a former
        in-name pointer is stripped, so a re-run over old output stays clean); the
        :class:`UuidSuffixTransformer` runs later (after renumbering) and writes
        the pointer to a standard ``REFN`` line instead.
        """
        original_name = _get_name_value(individual)
        givn_src = ""
        surn_src = ""
        for child in individual.get_child_elements():
            if child.get_tag() == "NAME":
                givn_src, surn_src = _get_name_subtags(child)
                break
        name_line, givn_line, surn_line = to_initials_parts(original_name, givn_src, surn_src)
        for child in list(individual.get_child_elements()):
            if child.get_tag() not in _KEEP_TAGS:
                _remove_child(individual, child)
        name_el = individual.new_child_element("NAME", value=name_line)
        if givn_line is not None:
            name_el.new_child_element("GIVN", value=givn_line)
        if surn_line is not None:
            name_el.new_child_element("SURN", value=surn_line)
