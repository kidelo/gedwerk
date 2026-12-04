"""Command-line interface for ``gedwerk-diff``.

Usage::

    gedwerk-diff OLD.ged NEW.ged [--json] [--exit-code] [-v] [--version]

Compares the logical content of two GEDCOM files.  Records are matched by
identity (name + birth/death years for individuals; member identities for
families), so differences in the pointer scheme (e.g. after
``--renumber-ids``) do not show up as noise.

Exit codes:

* ``0`` — the two files are logically identical, or the run is being used only
  to print a report (diff was printed). Use ``--exit-code`` to make a
  non-empty diff return ``1``.
* ``1`` — the files differ (only when ``--exit-code`` is set).
* ``2`` — usage error, unreadable file, or unparseable GEDCOM.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from gedcom.parser import Parser

from gedwerk import __version__
from gedwerk.core.io import ENCODINGS, decode_gedcom_bytes

from .diff import diff_roots
from .model import ChangeKind, Diff, DiffChange

LOG = logging.getLogger("gedwerk.diff")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gedwerk-diff",
        description="Structured INDI/FAM diff between two GEDCOM files (by identity).",
    )
    parser.add_argument("old", type=Path, help="original (old) GEDCOM file")
    parser.add_argument("new", type=Path, help="modified (new) GEDCOM file")
    parser.add_argument("--json", action="store_true", help="emit JSON (machine-readable)")
    parser.add_argument(
        "--encoding",
        choices=ENCODINGS,
        default="auto",
        help="input encoding for both files: 'auto' (UTF-8, BOM-aware, CP1252 "
        "fallback) or a forced 'utf-8'/'cp1252'",
    )
    parser.add_argument(
        "--exit-code",
        action="store_true",
        help="return exit code 1 when the files differ",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true", help="verbose logging")
    return parser


def _load(path: Path, encoding: str) -> Parser | None:
    """Parse *path*; return ``None`` when it is missing or not GEDCOM."""
    if not path.is_file():
        return None
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    try:
        data = decode_gedcom_bytes(raw, encoding=encoding)
    except UnicodeDecodeError:
        return None
    try:
        parser = Parser()
        parser.parse(data.splitlines(keepends=True), strict=False)
        return parser
    except Exception:
        return None


def _describe_change(change: DiffChange) -> str:
    if change.kind is ChangeKind.ADDED:
        return f"  + {change.record} {change.pointer_b or 'added'}"
    if change.kind is ChangeKind.REMOVED:
        return f"  - {change.record} {change.pointer_a or 'removed'}"
    parts = [f"{name}: {old!r} -> {new!r}" for name, old, new in change.fields]
    ident = change.identity
    label = ""
    if isinstance(ident, dict) and ident.get("name"):
        label = f" ({ident['name']})"
    return f"  ~ {change.record}{label}: " + "; ".join(parts)


def _render_human(result: Diff, out: TextIO | None = None) -> None:
    out = out if out is not None else sys.stdout
    for section in ("added", "removed", "changed"):
        items = getattr(result, section)
        if not items:
            continue
        out.write(f"{section}:\n")
        for change in items:
            out.write(_describe_change(change) + "\n")
        out.write("\n")
    if result.has_changes:
        out.write(
            f"{len(result.added)} added, {len(result.removed)} removed, "
            f"{len(result.changed)} changed\n"
        )
    else:
        out.write("no differences\n")


def _render_json(result: Diff) -> None:
    import json

    sys.stdout.write(json.dumps(result.to_dict(), indent=2) + "\n")


def _rc_for(result: Diff, exit_code: bool) -> int:
    if result.has_changes and exit_code:
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING)

    old = _load(args.old, args.encoding)
    if old is None:
        LOG.error("%s is missing or not valid GEDCOM 5.5 data", args.old)
        return 2
    new = _load(args.new, args.encoding)
    if new is None:
        LOG.error("%s is missing or not valid GEDCOM 5.5 data", args.new)
        return 2

    result = diff_roots(old.get_root_element(), new.get_root_element())
    if args.json:
        _render_json(result)
    else:
        _render_human(result)
    return _rc_for(result, args.exit_code)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
