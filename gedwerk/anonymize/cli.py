"""Command-line interface for ``gedwerk-anonymize``."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime
from pathlib import Path

from gedcom.parser import Parser

from gedwerk import __version__
from gedwerk.core.io import ENCODINGS, decode_gedcom_bytes

from ..analyze.validate import validate
from .pipeline import Anonymizer

LOG = logging.getLogger("gedwerk.anonymize")


def _parse_date(value: str) -> date:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:  # pragma: no cover - argparse validation
        raise argparse.ArgumentTypeError(f"invalid date {value!r}, expected YYYY-MM-DD") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gedwerk-anonymize",
        description="Anonymize GEDCOM genealogical files to protect living people.",
    )
    parser.add_argument("input", type=Path, help="source GEDCOM file")
    parser.add_argument("output", type=Path, help="destination GEDCOM file")
    parser.add_argument(
        "--reference-date",
        type=_parse_date,
        default=date.today(),
        help="reference date used for age calculations (YYYY-MM-DD); defaults to today",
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
        help="input encoding: 'auto' (UTF-8, BOM-aware, CP1252 fallback on "
        "decode failure — covers '1 CHAR ANSI' files) or a forced 'utf-8'/"
        "'cp1252'; the output file is always written as UTF-8 "
        "(privacy mode sets HEAD/CHAR accordingly)",
    )
    parser.add_argument(
        "--no-uuid-suffix",
        action="store_true",
        help="do not append the record pointer (e.g. @I1@) to private names "
        "(this suffix is applied by default so identical names stay distinguishable)",
    )
    parser.add_argument(
        "--estimate-birth",
        action="store_true",
        help="estimate a decade birth year for individuals without one, using "
        "recorded anchors (parents, children, siblings, spouse, grandparents) "
        "up to three generations away; off by default",
    )
    parser.add_argument(
        "--prior",
        choices=["off", "on", "auto"],
        default="auto",
        help="learned age-difference prior mode: "
        "'off' = never use it (heuristic anchors only); "
        "'on' = always use it (force, gate not consulted); "
        "'auto' = use it when the pedigree is dense enough (default), "
        "otherwise fall back to heuristics.  Only relevant with --estimate-birth.",
    )
    parser.add_argument(
        "--lambda-nw",
        type=float,
        default=None,
        help="flatten weight parameter for the age prior "
        "(default -log(0.5)/100, sequoia style: W=0.5 at N=100 pairs); "
        "only relevant with --estimate-birth",
    )
    parser.add_argument(
        "--max-age-parent",
        type=int,
        default=None,
        help="upper bound on parental age used to size the prior's columns "
        "(in years; default auto-detected to the widest observed "
        "parent-offspring gap, clamped to at least 70); "
        "only relevant with --estimate-birth",
    )
    parser.add_argument(
        "--min-age-parent",
        type=int,
        default=None,
        help="lower bound on parental age used to size the prior's columns "
        "(default 1); only relevant with --estimate-birth",
    )
    parser.add_argument(
        "--no-smooth",
        action="store_true",
        help="disable prior smoothing (use the raw observed gap distribution); "
        "only relevant with --estimate-birth",
    )
    parser.add_argument(
        "--min-confidence",
        choices=["low", "medium", "high"],
        default="low",
        help="only write birth estimates at or above this confidence level "
        "(only relevant with --estimate-birth)",
    )
    parser.add_argument(
        "--max-depth",
        type=int,
        default=3,
        help="how many generations away recorded anchors may be for "
        "birth-year estimation (default 3; only relevant with --estimate-birth)",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        dest="report_path",
        help="write the per-person audit CSV to this path instead of the default <output>.csv",
    )
    parser.add_argument(
        "--no-report",
        action="store_true",
        dest="no_report",
        default=False,
        help="do NOT write the per-person audit CSV (by default a CSV report is "
        "written next to the output file: <output> + .csv)",
    )
    parser.add_argument(
        "--renumber-ids",
        action="store_true",
        help="renumber the surviving INDI and FAM records to contiguous IDs "
        "(@I1..@In, @F1..@Fm), rewriting every cross-reference; off by default, "
        "and a no-op when the IDs are already contiguous (e.g. on a second run)",
    )
    parser.add_argument(
        "--annotate",
        action="store_true",
        help="run in 1:1 passthrough annotation mode instead of privacy mode.  "
        "The sensitive-data sweep, private-record stripping, family scrubbing, "
        "orphan cleanup, ID renumbering and pointer-suffix steps are all SKIPPED "
        "(every person's data stays in the output).  Instead three additive "
        "disclosure markers are added: (1) a ``EST BET <lo> AND <hi>`` birth "
        "range on individuals whose years are not recorded, (2) a bare ``DEAT`` "
        "line (no date) on definite-dead people who have no own death/burial "
        "record, and (3) a neutral German NOTE about the estimation in HEAD.  "
        "Estimation runs even without --estimate-birth.  Privacy-mode flags "
        "(--no-uuid-suffix, --renumber-ids) are then silently ignored.",
    )
    parser.add_argument(
        "--changes-only",
        action="store_true",
        help="annotate mode, but prune the output to only the persons that "
        "actually received an EST band or a bare DEAT marker, plus the FAMs "
        "that contain at least one of them.  All OBJE / SOUR top-level records "
        "and the corresponding 1 OBJE / 1 SOUR sub-lines on the kept records "
        "are dropped.  HEAD and TRLR are kept.  Requires --annotate (it is "
        "implicitly implied by this flag); privacy-mode flags remain inert.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true", help="verbose logging")
    return parser


def _load(data: bytes, lenient: bool) -> Parser | None:
    """Parse UTF-8 *data*; return None when it is not valid GEDCOM."""
    try:
        parser = Parser()
        parser.parse(data.splitlines(keepends=True), strict=not lenient)
        return parser
    except Exception:
        return None


def _is_utf8(data: bytes) -> bool:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING)

    try:
        raw = args.input.read_bytes()
    except OSError as exc:
        LOG.error("could not read %s: %s", args.input, exc)
        return 1

    try:
        utf8 = decode_gedcom_bytes(raw, encoding=args.encoding)
    except UnicodeDecodeError as exc:
        LOG.error(
            "%s is not valid %s data: %s (try --encoding auto)",
            args.input,
            args.encoding,
            exc,
        )
        return 1

    if args.encoding == "auto" and not raw.startswith(b"\xef\xbb\xbf") and not _is_utf8(raw):
        LOG.warning(
            "%s is not UTF-8; it was decoded as CP1252.  The output file is written as UTF-8.",
            args.input,
        )

    parser = _load(utf8, lenient=args.lenient)
    if parser is None:
        LOG.error("%s is not valid GEDCOM 5.5 data", args.input)
        return 1

    if args.no_report:
        report_path = None
    elif args.report_path is not None:
        report_path = args.report_path
    else:
        report_path = args.output.with_suffix(".csv")

    annotate_requested = args.annotate or args.changes_only
    anonymizer = Anonymizer(
        now=args.reference_date,
        uuid_suffix=not args.no_uuid_suffix,
        estimate_birth=args.estimate_birth,
        min_confidence=args.min_confidence,
        max_depth=args.max_depth,
        report_path=report_path,
        renumber_ids=args.renumber_ids,
        prior_mode=args.prior,
        lambda_nw=args.lambda_nw,
        max_age_parent=args.max_age_parent,
        min_age_parent=args.min_age_parent,
        smooth=not args.no_smooth,
        mode="annotate" if annotate_requested else "privacy",
        changes_only=args.changes_only,
    )
    anonymizer.anonymize(parser.get_root_element())

    try:
        with args.output.open("w", encoding="utf-8", newline="") as handle:
            parser.save_gedcom(handle)
    except OSError as exc:
        LOG.error("could not write %s: %s", args.output, exc)
        return 1

    # Safety net: the pipeline must never emit a structurally broken file.
    report = validate(parser.get_root_element())
    for issue in report.errors:
        LOG.error("post-validation %s: %s", issue.code, issue.message)
    if report.has_errors:
        LOG.error(
            "%s failed post-validation (%d error(s)); the output file was written",
            args.output,
            len(report.errors),
        )
        return 1

    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
