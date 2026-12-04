"""Findings and report containers for ``gedwerk-analyze``.

An :class:`Issue` is one structural or chronology finding; a
:class:`Report` collects all issues from a single :func:`validate` run and
exposes them as a plain dict (for JSON output).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

Severity = Literal["error", "warning"]


@dataclass
class Issue:
    """One validation finding.

    :param code: stable machine-readable code, e.g. ``E_DANG_REF`` or
        ``W_PARENT_TOO_YOUNG``.
    :param severity: ``"error"`` (structural / chronology-breaking, drives
        exit code 1) or ``"warning"`` (suspicious but recoverable).
    :param pointer: the record pointer the finding applies to (best effort).
    :param message: human-readable description (no full names, no raw dates).
    """

    code: str
    severity: Severity
    pointer: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "severity": self.severity,
            "pointer": self.pointer,
            "message": self.message,
        }


class Report:
    """Collected :class:`Issue` items from one validation run."""

    def __init__(self) -> None:
        self._issues: list[Issue] = []

    def add(self, code: str, severity: Severity, pointer: str, message: str) -> None:
        self._issues.append(Issue(code=code, severity=severity, pointer=pointer, message=message))

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self._issues if i.severity == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self._issues if i.severity == "warning"]

    def __len__(self) -> int:
        return len(self._issues)

    @property
    def has_errors(self) -> bool:
        return any(i.severity == "error" for i in self._issues)

    def to_dict(self) -> dict[str, list[dict[str, str]]]:
        return {
            "errors": [i.to_dict() for i in self.errors],
            "warnings": [i.to_dict() for i in self.warnings],
        }

    def to_json(self, **kwargs: Any) -> str:
        return json.dumps(self.to_dict(), **kwargs)
