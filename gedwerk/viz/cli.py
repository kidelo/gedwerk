"""Command-line interface for ``gedwerk-viz``.

Usage::

    gedwerk-viz SOURCE_GED AUDIT_CSV [-o OUT.pdf]
                      [--title TITLE]
                      [--no-hash]
                      [-v]

Exit codes:

* ``0`` — success;
* ``2`` — usage error, unreadable file, or unparseable GEDCOM.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

from .. import __version__
from ..core.io import ENCODINGS
from .data import build_payload, load_audit_csv, read_source, read_source_sha256
from .render import render

LOG = logging.getLogger("gedwerk.viz")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gedwerk-viz",
        description=("Render a 2-page A4 PDF deep-insights report about an anonymization run."),
    )
    parser.add_argument(
        "input",
        type=Path,
        help="source GEDCOM file (the one fed to gedwerk-anonymize)",
    )
    parser.add_argument(
        "audit_csv",
        type=Path,
        help="audit CSV written by gedwerk-anonymize (one row per person)",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="output PDF path (defaults to <input>_viz.pdf)",
    )
    parser.add_argument(
        "--title",
        default=None,
        help="custom title for the report footer (defaults to 'gedwerk visualization')",
    )
    parser.add_argument(
        "--no-hash",
        action="store_true",
        help="do not compute the SHA-256 of the source GEDCOM (faster, weaker fingerprint)",
    )
    parser.add_argument(
        "--encoding",
        choices=ENCODINGS,
        default="auto",
        help="source GEDCOM encoding: 'auto' (UTF-8, BOM-aware, CP1252 "
        "fallback) or a forced 'utf-8'/'cp1252'",
    )
    parser.add_argument(
        "--now-utc",
        type=str,
        default=None,
        help="ISO-8601 UTC timestamp to stamp in the footer (defaults to now)",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="verbose logging")
    return parser


def _now_utc(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SystemExit(f"--now-utc is not a valid ISO-8601 time: {exc}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING)

    if not args.input.is_file():
        LOG.error("no such file: %s", args.input)
        return 2
    if not args.audit_csv.is_file():
        LOG.error("no such file: %s", args.audit_csv)
        return 2

    try:
        root = read_source(args.input, encoding=args.encoding)
    except ValueError as exc:
        LOG.error("%s", exc)
        return 2

    try:
        rows = load_audit_csv(args.audit_csv)
    except (OSError, UnicodeDecodeError) as exc:
        LOG.error("could not read %s: %s", args.audit_csv, exc)
        return 2

    if rows and all(r.est_outcome is None for r in rows):
        LOG.warning(
            "no estimates in %s — the estimation-outcome matrix will be empty and "
            "no 'estimated' bars will appear in the Birth-year chart.  Re-run: "
            "gedwerk-anonymize --estimate-birth <source> <output> to populate the audit CSV.",
            args.audit_csv,
        )

    sha = None if args.no_hash else read_source_sha256(args.input)
    out_path: Path = (
        args.output
        if args.output is not None
        else args.input.with_name(args.input.stem + "_viz.pdf")
    )
    payload = build_payload(
        source=root,
        audit_rows=rows,
        title=args.title,
        source_sha256=sha,
        now_utc=_now_utc(args.now_utc),
    )
    try:
        render(payload, out_path)
    except Exception as exc:  # noqa: BLE001 - reportlab raises many exception types
        LOG.error("render failed: %s", exc)
        return 2
    LOG.info("wrote %s (%d bytes)", out_path, out_path.stat().st_size)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
