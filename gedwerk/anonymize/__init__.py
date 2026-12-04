"""Anonymize GEDCOM genealogical files to protect living people.

Public surface:

* :class:`.pipeline.Anonymizer` — the pipeline: ordered transforms over a
  parsed GEDCOM root element.
* :class:`.report.AuditReporter` — the per-person audit CSV writer.
* :class:`.transforms.PipelineContext` and :class:`.transforms.Transformer` —
  the transformer protocol every step implements.
* :func:`.cli.main` / :func:`.cli.run` — the ``gedwerk-anonymize`` entry
  point (also ``python -m gedwerk.anonymize``).
"""

from __future__ import annotations

from .pipeline import Anonymizer
from .report import AuditReporter
from .transforms import PipelineContext, Transformer

__all__ = [
    "Anonymizer",
    "AuditReporter",
    "PipelineContext",
    "Transformer",
]
