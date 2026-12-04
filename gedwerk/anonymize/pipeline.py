"""The ordered anonymization pipeline.

There are two modes (``Anonymizer.mode``):

``"privacy"`` (default, backwards-compatible)
---------------------------------------------
Transformer order:

 0. :class:`EstimateBirthTransformer` (opt-in with ``estimate_birth=True``) -
     add a ``BIRT DATE ABT <decade>`` estimate to every individual without a
     recorded birth year, using recorded anchors three generations deep.  Runs
     first so it can see the richest data before the sweep.
 1. :class:`SensitiveDataTransformer` - sweep sensitive tags (contact data,
     ID numbers, education/health facts, custom ``_`` tags ...), reduce ADDR/RESI
     to city, delete top-level NOTE, SOUR and SUBM records, and reduce the
     ``HEAD`` record to neutral format metadata (``CHAR``, ``DATE``, ``GEDC``).
 2. :class:`Utf8CharTransformer` - set ``HEAD/CHAR UTF-8`` (or add the line),
     so the declared charset matches the UTF-8 output file.
 3. :class:`IndividualTransformer` - decide privacy + strip private records.
 4. :class:`FamilyTransformer` - family event-field scrubbing (the record is
     always kept; free text is blanked when any spouse is private).
 5. :class:`RemoveOrphanedRecordsTransformer` - drop OBJE records that are no
     longer referenced anywhere.
 6. :class:`RenumberIdsTransformer` (opt-in with ``renumber_ids=True``) -
     renumber INDI/FAM records to contiguous ``@I1..@In`` / ``@F1..@Fm`` so
     downstream tools see a clean id sequence.
 7. :class:`UuidSuffixTransformer` (opt-out with ``uuid_suffix=False``) -
     append each private individual's pointer to its first NAME.

``"annotate"`` (1:1 passthrough mode)
-------------------------------------
The sensitive sweep, individual stripping, family scrubbing, orphan cleanup,
renumbering, and pointer-suffix transformers **do not run** — living people's
data stays in the output.  Only three additive, disclosing markers are added,
in order:

 1. :class:`EstimateBirthTransformer` with ``style="est_range"`` - writes
    ``BIRT DATE EST BET <lo> AND <hi>`` (never ``ABT <decade>``).  The
    estimator is **always** active in annotate mode, independent of
    ``estimate_birth``.
 2. :class:`DeathMarkerTransformer` - adds a bare ``DEAT`` line (no ``DATE``)
    to definite-dead individuals who have no own ``DEAT``/``BURI``.  No other
    record is touched.
  3. :class:`ProvenanceNoteTransformer` - adds a single German NOTE to the
     ``HEAD`` record disclosing that some birth years were estimated by gentle;
     idempotent (skips if the sentinel phrase is already present).

With ``changes_only=True`` (annotate mode only) a fourth transformer,
:class:`ChangesOnlyTransformer`, runs last and prunes the tree to only the
changed individuals + their families (see :class:`Anonymizer` for details).

``definite_dead`` is pre-filled by :meth:`Anonymizer.anonymize` in both
modes (own ``DEAT``/``BURI`` + inferred children of a parent who died more than
100 years before ``now``) — :class:`DeathMarkerTransformer` builds on it.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from gedwerk import __version__ as _GEDWERK_VERSION

from ..core.ageprior import (
    DEFAULT_LAMBDA_NW,
    AgePrior,
    gate,
    make_age_prior,
)
from .ageprior_extract import extract as _extract_priors
from .report import AuditReporter
from .transforms import (
    ChangesOnlyTransformer,
    DeathMarkerTransformer,
    EstimateBirthTransformer,
    FamilyTransformer,
    IndividualTransformer,
    PipelineContext,
    ProvenanceNoteTransformer,
    RemoveOrphanedRecordsTransformer,
    RenumberIdsTransformer,
    SensitiveDataTransformer,
    Transformer,
    Utf8CharTransformer,
    UuidSuffixTransformer,
)

if TYPE_CHECKING:
    from gedcom.element.element import Element

LOG = logging.getLogger(__name__)

_CONFIDENCE = ("low", "medium", "high")


@dataclass
class Anonymizer:
    """Anonymize a parsed GEDCOM tree.

    :param now: the reference date used for age/longevity calculations.
        Defaults to the real current date; injectable for deterministic tests.
    :param uuid_suffix: when True (default), write each private
        individual's pointer (e.g. ``@I3@``) to a ``REFN`` line so identical
        anonymized names remain distinguishable.  Disable with ``False``.
    :param estimate_birth: when True, estimate a decade birth year for every
        individual without one (opt-in; off by default for backward
        compatibility).
    :param min_confidence: when estimating, only write estimates at or above
        this confidence (``"low"`` by default, so nothing is dropped).
    :param max_depth: how many generations up and down the tree to search for
        recorded anchors (default 3).
    :param report_path: when set, write a per-person audit CSV (name, original
        and estimated dates, private/final) to this path.  CLI default is a
        path derived from the output file; the CLI's ``--no-report`` flag
        passes ``None`` to disable.  ``None`` (library default) disables the
        report entirely.
    :param renumber_ids: when True, renumber the surviving ``INDI``/``FAM``
        records to contiguous ``@I1..@In`` / ``@F1..@Fm`` ids (off by default;
        no-op when the ids are already contiguous).
    :param mode: ``"privacy"`` (default) or ``"annotate"`` (1:1 passthrough
        with disclosure markers instead of removal).
    :param changes_only: when True, run only the annotate-mode transformers
        and then prune the tree down to the individuals that actually
        received an ``EST BET`` band or a bare ``DEAT`` marker — plus the
        ``FAM``s that contain at least one of those individuals.  All
        ``OBJE``/``SOUR`` top-level records and all ``1 OBJE @..@`` /
        ``1 SOUR @..@`` sub-lines on the kept records are dropped, so no
        dangling references survive.  ``HEAD`` (with the provenance NOTE) and
        ``TRLR`` are kept.  Requires ``mode="annotate"``; raises ``ValueError``
        otherwise.
    """

    now: date = date.today()
    uuid_suffix: bool = True
    estimate_birth: bool = False
    min_confidence: str = "low"
    max_depth: int = 3
    report_path: Path | None = None
    renumber_ids: bool = False
    prior_mode: str = "auto"  # "off" | "on" | "auto"
    lambda_nw: float | None = None
    max_age_parent: int | None = None
    min_age_parent: int | None = None
    smooth: bool = True
    mode: str = "privacy"  # "privacy" | "annotate"
    changes_only: bool = False  # annotate-only: keep only changed INDI / FAM

    def __post_init__(self) -> None:
        if self.min_confidence not in _CONFIDENCE:
            raise ValueError(
                f"min_confidence must be one of {_CONFIDENCE}, got {self.min_confidence!r}"
            )
        if self.prior_mode not in ("off", "on", "auto"):
            raise ValueError(
                f"prior_mode must be one of ('off', 'on', 'auto'), got {self.prior_mode!r}"
            )
        if self.mode not in ("privacy", "annotate"):
            raise ValueError(f"mode must be 'privacy' or 'annotate', got {self.mode!r}")
        if self.changes_only and self.mode != "annotate":
            raise ValueError("changes_only=True requires mode='annotate'")

    def _build_prior(self, records: dict[str, Element]) -> AgePrior | None:
        """Learn the age-difference prior from the pedigree, or return None.

        * ``prior_mode="off"`` → always None (heuristic anchors only).
        * ``prior_mode="on"``  → always return the learned prior (gate not
          consulted; useful for forced use on a pedigree the caller knows is
          dense enough).
        * ``prior_mode="auto"`` → return the learned prior only when the global
          + per-column gate passes (sparse pedigrees stay on the heuristic
          anchors so the estimate is unchanged).

        Any failure to build the prior (pedigree too small, no PO pairs, …)
        silently returns None and logs at ``INFO`` — never an exception.
        """
        if self.prior_mode == "off":
            return None
        pedigree, sibling_groups, birth = _extract_priors(records)
        try:
            prior = make_age_prior(
                pedigree,
                sibling_groups,
                birth,
                min_age_parent=self.min_age_parent or 1,
                max_age_parent=self.max_age_parent,
                lambda_nw=self.lambda_nw if self.lambda_nw is not None else DEFAULT_LAMBDA_NW,
                smooth=self.smooth,
            )
        except (ValueError, ArithmeticError, IndexError, LookupError):
            LOG.info("age prior: pedigree too sparse to build a prior; using heuristics")
            return None
        if self.prior_mode == "on":
            return prior
        g = gate(pedigree, sibling_groups, birth, prior)
        if g.enabled:
            return prior
        reason = "; ".join(g.reasons) or "no per-column gate passed"
        LOG.info("age prior gate disabled (%s); using heuristic anchors only", reason)
        return None

    def _default_transformers(self, records: dict[str, Element]) -> list[Transformer]:
        if self.mode == "annotate":
            return self._annotate_transformers(records)
        return self._privacy_transformers(records)

    def _annotate_transformers(self, records: dict[str, Element]) -> list[Transformer]:
        # ``annotate`` is a 1:1 passthrough: the sensitive sweep, individual
        # stripping, family scrubbing, orphan cleanup, renumbering and pointer
        # suffix all *do not* run, so living people's data stays in the output.
        # Only three additive, disclosing markers are added:
        #   (1) birth estimates as ``EST BET <lo> AND <hi>`` (always on — the
        #       estimator runs even without ``estimate_birth=True``);
        #   (2) a bare ``DEAT`` marker (no date) on definite-dead people who
        #       have no own DEAT/BURI;
        #   (3) a neutral German NOTE in the HEAD record.
        prior = self._build_prior(records)
        transformers = [
            EstimateBirthTransformer(
                min_confidence=self.min_confidence,
                max_depth=self.max_depth,
                prior=prior,
                style="est_range",
            ),
            DeathMarkerTransformer(),
            ProvenanceNoteTransformer(
                f"Geburtsjahre teilweise von gedwerk {_GEDWERK_VERSION} geschätzt (EST-Band)."
            ),
        ]
        if self.changes_only:
            transformers.append(ChangesOnlyTransformer())
        return transformers

    def _privacy_transformers(self, records: dict[str, Element]) -> list[Transformer]:
        # Order matters: estimation runs first so it can see the richest
        # recorded anchors before the sensitive sweep strips or reduces them.
        # Then sensitive data is swept, the family decisions depend on the
        # individual decisions, orphans are cleaned once the tree is final, and
        # the pointer suffix is applied last (and only to the names that the
        # individual transformer produced).
        transformers: list[Transformer] = []
        if self.estimate_birth:
            prior = self._build_prior(records)
            transformers.append(
                EstimateBirthTransformer(
                    min_confidence=self.min_confidence,
                    max_depth=self.max_depth,
                    prior=prior,
                )
            )
        transformers += [
            SensitiveDataTransformer(),
            Utf8CharTransformer(),
            IndividualTransformer(),
            FamilyTransformer(),
            RemoveOrphanedRecordsTransformer(),
        ]
        if self.renumber_ids:
            transformers.append(RenumberIdsTransformer())
        if self.uuid_suffix:
            transformers.append(UuidSuffixTransformer())
        return transformers

    def anonymize(self, root: Element) -> Element:
        """Mutate and return *root* by applying every transformer in order."""
        records = self.get_records(root)
        reporter = AuditReporter() if self.report_path is not None else None
        ctx = PipelineContext(now=self.now, records=records, reporter=reporter)
        # Pre-fill definite_dead so transformers can use it without re-scanning.
        for pointer, rec in records.items():
            if rec.get_tag() != "INDI":
                continue
            for child in rec.get_child_elements():
                if child.get_tag() in ("DEAT", "BURI"):
                    ctx.definite_dead.add(pointer)
                    break

        # Inferred death: a child of a parent who died >100 years ago
        # is certainly dead, even without their own DEAT/BURI record.
        def _dy(rec_el: Element) -> int | None:
            for c in rec_el.get_child_elements():
                if c.get_tag() in ("DEAT", "BURI"):
                    for gc in c.get_child_elements():
                        if gc.get_tag() == "DATE":
                            m = re.match(r"(\d{4})", gc.get_value() or "")
                            if m:
                                return int(m.group(1))
                    break
            return None

        parent_deaths: dict[str, int] = {}
        parent_kids: dict[str, set[str]] = {}
        for ptr, rec in records.items():
            t: str = rec.get_tag()
            if t == "INDI":
                y = _dy(rec)
                if y is not None:
                    parent_deaths[ptr] = y
            elif t == "FAM":
                kids: set[str] = set()
                h = ""
                w = ""
                for c in rec.get_child_elements():
                    ct: str = c.get_tag()
                    cv: str = c.get_value() or ""
                    if ct == "CHIL":
                        kids.add(cv)
                    elif ct == "HUSB":
                        h = cv
                    elif ct == "WIFE":
                        w = cv
                for p in (h, w):
                    if p:
                        parent_kids.setdefault(p, set()).update(kids)
        cutoff: int = self.now.year - 100
        for p, y in parent_deaths.items():
            if y < cutoff:
                for k in parent_kids.get(p, set()):
                    if k in records:
                        ctx.definite_dead.add(k)
        if reporter is not None:
            for rec in records.values():
                if rec.get_tag() == "INDI":
                    reporter.snapshot(rec)
        for transformer in self._default_transformers(records):
            transformer.transform(root, ctx)
        if reporter is not None:
            for rec in records.values():
                if rec.get_tag() == "INDI":
                    reporter.finalize(rec, ctx.is_private(rec.get_pointer()))
        if self.report_path is not None and reporter is not None:
            try:
                reporter.write(self.report_path)
            except OSError as exc:
                LOG.error("could not write report %s: %s", self.report_path, exc)
        LOG.info(
            "anonymized %d of %d individuals",
            len(ctx.private_individuals),
            len(records),
        )
        return root

    @staticmethod
    def get_records(root: Element) -> dict[str, Element]:
        """Return top-level pointer -> record for every pointed logical record."""
        records: dict[str, Element] = {}
        for child in root.get_child_elements():
            if child.get_pointer():
                records[child.get_pointer()] = child
        return records
