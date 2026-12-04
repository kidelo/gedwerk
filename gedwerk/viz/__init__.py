"""Render a 2-page A4 PDF deep-insights report about an anonymization run.

Inputs:

* the source GEDCOM file (used to recompute statistics, run validation, and
  load the learned age-difference prior);
* the audit CSV produced by ``gedwerk-anonymize`` (one row per person, with
  the *original* birth/death dates, the estimate decade, the confidence
  tier, an est-note, and the privacy decision).

The renderer is a **static** PDF (no web view, no interactivity).  Every
value on the page is derived from the inputs above; nothing personal is
added.  The feature is read-only: it never modifies either input file.

Run with ``gedwerk-viz`` (or ``python -m gedwerk.viz``).
"""

from __future__ import annotations

from .cli import main
from .data import (
    BirthBucket,
    ConfidenceColumnCell,
    DeathBucket,
    EstimationOutcome,
    FindingCount,
    Kpis,
    PersonDerived,
    PriorColumnState,
    PriorInfo,
    RenderPayload,
    build_payload,
    load_audit_csv,
    read_source,
    read_source_sha256,
)
from .render import render

__all__ = [
    "main",
    "render",
    "build_payload",
    "load_audit_csv",
    "read_source",
    "read_source_sha256",
    "BirthBucket",
    "DeathBucket",
    "EstimationOutcome",
    "ConfidenceColumnCell",
    "FindingCount",
    "Kpis",
    "PersonDerived",
    "PriorColumnState",
    "PriorInfo",
    "RenderPayload",
]
