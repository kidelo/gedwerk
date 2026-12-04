"""Inspect and validate GEDCOM genealogical files.

Run with ``gedwerk-analyze`` (or ``python -m gedwerk.analyze``) to:

* collect statistics (counts, sex breakdown, birth/death year ranges,
  birth-date precision, orphan individuals);
* validate structure and chronology (dangling references, duplicate pointers,
  death before birth, child before parent, impossible parent ages, …);
* emit JSON output (``--json``) for scripting pipelines;
* export individuals and families as CSV or JSON (``--csv`` / ``--json``).

The feature is read-only: it never modifies the input file.
"""

from __future__ import annotations

from .cli import main
from .model import Issue, Report
from .stats import Stats, collect_stats
from .validate import validate

__all__ = ["Stats", "collect_stats", "Issue", "Report", "validate", "main"]
