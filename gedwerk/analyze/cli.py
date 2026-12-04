"""Command-line interface for ``gedwerk-analyze``.

Usage::

    gedwerk-analyze FILE [stats|validate] [--json] [--quiet] [--lenient] [-v]
                         [--version]

Exit codes:

* ``0`` — success, no error-severity findings;
* ``1`` — one or more ``E_*`` (error) findings during validation;
* ``2`` — usage error, unreadable file, or unparseable GEDCOM.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from gedcom.parser import Parser

from gedwerk import __version__
from gedwerk.core.export import export_csv, export_individual_rows, export_json
from gedwerk.core.io import ENCODINGS, decode_gedcom_bytes
from gedwerk.core.mojibake import fix_mojibake

from .model import Report
from .stats import Stats, collect_stats
from .validate import validate

LOG = logging.getLogger("gedwerk.analyze")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gedwerk-analyze",
        description="Inspect and validate GEDCOM genealogical files.",
    )
    parser.add_argument(
        "input",
        type=Path,
        help="source GEDCOM file",
    )
    parser.add_argument(
        "mode",
        nargs="?",
        choices=["stats", "validate", "export"],
        default="stats",
        help="operation to run (defaults to stats)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit JSON on stdout (machine-readable)",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="suppress the human-readable summary (only emit JSON or errors)",
    )
    parser.add_argument(
        "--lenient",
        action="store_true",
        help="parse non-strictly, tolerating minor GEDCOM format violations",
    )
    parser.add_argument(
        "--encoding",
        choices=ENCODINGS,
        default="auto",
        help="input encoding: 'auto' (UTF-8, BOM-aware, CP1252 fallback) or a "
        "forced 'utf-8'/'cp1252'",
    )
    parser.add_argument(
        "--fix-mojibake",
        action="store_true",
        help="repair double-encoded text (e.g. Müller → MÃ¼ller)",
    )
    parser.add_argument(
        "--csv",
        action="store",
        help="write individual rows to CSV when mode='export'",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="verbose logging")
    return parser


def _parse(data: bytes, lenient: bool) -> Parser | None:
    """Parse UTF-8 *data*; return ``None`` when it is not valid GEDCOM."""
    try:
        parser = Parser()
        parser.parse(data.splitlines(keepends=True), strict=not lenient)
        return parser
    except Exception:
        if not lenient:
            return None
        try:
            parser = Parser()
            parser.parse(data.splitlines(keepends=True), strict=False)
            return parser
        except Exception:
            return None


def _render_stats(s: Stats, fmt: str) -> None:
    if fmt == "json":
        import json

        sys.stdout.write(json.dumps(s.to_dict(), indent=2) + "\n")
        return
    if fmt == "quiet":
        return
    sex = s.sex
    birth = s.birth_year
    death = s.death_year
    prec = s.birth_date_precision
    sys.stdout.write(
        f"individuals:     {s.individuals}\n"
        f"families:        {s.families}\n"
        f"sex:             M={sex.get('M', 0)}  F={sex.get('F', 0)}  "
        f"U={sex.get('U', 0)}  X={sex.get('X', 0)}  other={sex.get('other', 0)}\n"
        f"birth year:      min={birth['min']}  max={birth['max']}  missing={birth['missing']}\n"
        f"death year:      min={death['min']}  max={death['max']}  missing={death['missing']}\n"
        f"name missing:    {s.name_missing}\n"
        f"orphan INDI:     {s.orphans}\n"
        f"birth precision: full={prec['full']}  approximate={prec['approximate']}  "
        f"partial={prec['partial']}  missing={prec['missing']}\n"
    )


def _render_report(report: Report, fmt: str) -> None:
    if fmt == "json":
        sys.stdout.write(report.to_json(indent=2) + "\n")
        return
    if fmt == "quiet":
        sys.stderr.write(f"{len(report.errors)} error(s), {len(report.warnings)} warning(s)\n")
        return
    for i in report.errors:
        sys.stdout.write(f"  [E] {i.code:24s} {i.pointer:8s} {i.message}\n")
    for i in report.warnings:
        sys.stdout.write(f"  [W] {i.code:24s} {i.pointer:8s} {i.message}\n")
    sys.stdout.write(f"\n{len(report.errors)} error(s), {len(report.warnings)} warning(s)\n")


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING)

    if not args.input.is_file():
        LOG.error("no such file: %s", args.input)
        return 2

    try:
        raw = args.input.read_bytes()
    except OSError as exc:
        LOG.error("could not read %s: %s", args.input, exc)
        return 2

    try:
        data = decode_gedcom_bytes(raw, encoding=args.encoding)
    except UnicodeDecodeError as exc:
        LOG.error("could not decode %s as %s: %s", args.input, args.encoding, exc)
        return 2

    if args.fix_mojibake:
        data = fix_mojibake(data.decode("utf-8")).encode("utf-8")

    parser = _parse(data, lenient=args.lenient)
    if parser is None:
        LOG.error("%s is not valid GEDCOM 5.5 data", args.input)
        return 2

    root = parser.get_root_element()
    fmt: str = "json" if args.json else ("quiet" if args.quiet else "text")

    if args.mode == "export":
        if not args.csv and not args.json:
            LOG.error("use --csv or --json with mode 'export'")
            return 2
        if args.csv:
            text = export_csv(export_individual_rows(root), [])
            with open(args.csv, "w", newline="", encoding="utf-8") as handle:
                handle.write(text)
        else:
            sys.stdout.write(export_json(export_individual_rows(root), []))
        return 0

    if args.mode == "stats":
        _render_stats(collect_stats(root), fmt)
        return 0

    if args.mode == "validate":
        report = validate(root)
        _render_report(report, fmt)
        return 1 if report.has_errors else 0

    # Unknown subcommand — argparse would normally have caught this.
    return 2  # pragma: no cover


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
