"""Structured INDI/FAM diff between two GEDCOM files.

Compares the *logical content* of an ``old`` and a ``new`` file — matching
individuals and families by their identifying fields (name, birth/death
years, family membership) rather than by their pointers, since the pointer
scheme is exactly what tools like ``gedwerk-anonymize --renumber-ids`` are
expected to change.

Run with ``gedwerk-diff`` (or ``python -m gedwerk.diff``).
"""

from __future__ import annotations

from .cli import build_parser, main
from .diff import diff_roots
from .model import ChangeKind, Diff, DiffChange

__all__ = [
    "ChangeKind",
    "Diff",
    "DiffChange",
    "build_parser",
    "diff_roots",
    "main",
]
