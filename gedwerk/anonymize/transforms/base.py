"""Transformer architecture for the anonymization pipeline."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from gedcom.element.element import Element

    from ...core.ageprior import AgePrior
    from ..report import AuditReporter


@dataclass
class PipelineContext:
    """Shared state carried through the ordered list of transformers."""

    now: date
    # Pointer -> element for all records (individuals, families, sources, ...).
    records: dict[str, Element]
    # Pointers of individuals the individual transformers decided to anonymize.
    private_individuals: set[str] = field(default_factory=set)
    # Optional per-person audit sink; None unless the operator requested a report.
    reporter: AuditReporter | None = None
    # Pointers of all individuals with a recorded DEAT or BURI (definitely dead).
    # Pre-filled by the pipeline; transformers may use it to make privacy /
    # estimate decisions without re-scanning the record tree.
    definite_dead: set[str] = field(default_factory=set)
    # Soft birth-year estimates keyed by pointer, filled in by
    # EstimateBirthTransformer.  Used for the audit report AND as a one-sided
    # soft-keep signal in the individual privacy rule (an estimate that puts
    # a person >= 100 years old against ``now`` keeps them).  It never
    # classifies a person as private.
    estimated_years: dict[str, int] = field(default_factory=dict)
    # Optional learned age-difference prior (``None`` when disabled or when the
    # pedigree is too sparse).  Refines (narrows / blends / rescales) anchors
    # in EstimateBirthTransformer; the heuristic anchors remain the floor.
    prior: AgePrior | None = None

    def is_private(self, pointer: str) -> bool:
        return pointer in self.private_individuals


class Transformer(ABC):
    """Base class for a single pipeline step."""

    @abstractmethod
    def transform(self, root: Element, ctx: PipelineContext) -> None:  # pragma: no cover - abstract
        """Mutate the GEDCOM tree rooted at *root*."""
        raise NotImplementedError
