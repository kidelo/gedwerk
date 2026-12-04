# Changelog

All notable changes to this project are documented here. This file follows the
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) format, and the
project uses [Semantic Versioning](https://semver.org).

**Release rule:** before **every push**, bump the version in
`gedwerk/__init__.py` (semver) and move all `[Unreleased]` entries into the
new version section here. The version in the push and the newest version
entry in this file must match.

## [Unreleased]

## [0.2.0] - 2026-12-04

### Added

- `gedwerk.core.mojibake` — pure detection and repair of double-encoded
  UTF-8 text (`Müller` → `MÃ¼ller`), with `looks_mojibake()` and
  `fix_mojibake()`.
- `gedwerk.core.export` — flat CSV/JSON export of individuals and families
  (`export_individual_rows`, `export_family_rows`, `export_csv`,
  `export_json`, `write_csv`).
- `gedwerk-analyze` now supports `--fix-mojibake` to repair double-encoded
  text before parsing, and a new `export` mode with `--csv PATH` /
  `--json` for spreadsheet-friendly output.
- Tests: `tests/test_mojibake.py`, `tests/test_export.py`,
  `tests/test_cli_export.py`.
- README updated with the new feature sections.

## [0.1.2] - 2026-12-04

### Changed

- Python support is now 3.10–3.12 (`requires-python = ">=3.10"`, classifiers
  and README updated). The 3.9 CI matrix leg was removed because the Ubuntu
  runner image does not provide a 3.9 interpreter.
- The release workflow no longer uploads to PyPI (PyPI is not a distribution
  target for this project); it verifies the tag, runs the full suite, and
  builds and checks the distributions only.

### Fixed

- Twine commands now use system pip instead of `.venv/bin/python`.

## [0.1.1] - 2026-12-04

### Fixed

- `pypdf` added to the dev requirements so the viz test suite (`tests/test_viz_cli.py`) runs in CI.

## [0.1.0] - 2026-12-04

First release of gedwerk, a toolkit of GEDCOM helper tools built on
[`python-gedcom`](https://pypi.org/project/python-gedcom/). Parsing, tree
manipulation and serialization are delegated to it; gedwerk never parses
GEDCOM itself.

### Added

- **`gedwerk.anonymize`** — anonymizes GEDCOM genealogical files to protect
  living people while preserving the family tree and all cross-references.
  Console script `gedwerk-anonymize` (also `python -m gedwerk.anonymize`).
  - Privacy pipeline (default): sensitive-data sweep on every record
    (drop list incl. `OBJE`/`SOUR`/`PHON`/`SSN`/`NICK`/`EDUC`/`CENS`/`BURI`/
    `FACI`/`FMIT`/`RFEM`/custom `_*` tags; `ADDR`/`RESI` → `CITY` only),
    top-level `NOTE`/`SOUR`/`SUBM` records removed, `HEAD` reduced to neutral
    format metadata (`CHAR`/`DATE`/`GEDC`), orphan `OBJE` records removed,
    private individuals stripped to `FAMS`/`FAMC` + a clean anonymized
    `NAME` (initials, `GIVN`/`SURN` structure preserved).
  - Privacy rules: living (no death record + no usable birth year ⇒ assumed
    living) and born within the last 75 years are privatized; inferred death
    (a parent died > 100 years before the reference date ⇒ child kept);
    `BURI` counts as a death record; partial and `BET` year ranges resolve to
    the oldest possible year for the privacy calculation only; the recorded
    values are never rewritten.
  - **`--estimate-birth`** (opt-in): decade `BIRT/DATE ABT <decade>` for
    missing birth years from recorded anchors (parents, grandparents,
    children, siblings, aunts/uncles, spouse, marriage, `CENS`+`AGE`,
    `BAPM`/`CHR`, `BURI`/`DEAT` inverted through an era/sex-aware lifespan
    prior, soft cohort prior, report-only coarse fallback); iterative to a
    fixpoint; confidence-tiered (`--min-confidence`); recorded years are
    never rewritten; idempotent. The estimate is also a soft *keep* signal
    (estimated age ≥ 100 ⇒ kept) — it is never used as a privacy classifier
    and never written into a private record.
  - **`--prior off|on|auto`** (default `auto`): learned age-difference prior
    (`gedwerk.core.ageprior`) — per-relationship gap distributions (M, P,
    FS, Grand, Great; MS/PS reserved) refined from the tree; refinement
    only, never a veto; auto-gated on pedigree density.
  - **`--annotate`** (1:1 passthrough): no personal data removed; adds an
    `EST BET <lo> AND <hi>` birth band for missing years, a bare `DEAT`
    (no date) on definite-dead people without own `DEAT`/`BURI`, and a
    neutral provenance NOTE in `HEAD`. Privacy flags are inert.
  - **`--changes-only`** (delta mode, implies `--annotate`): prunes the tree
    to the INDI that carry an EST band or bare `DEAT`, the FAMs with ≥1 such
    member, `HEAD` and `TRLR`; drops every top-level `OBJE`/`SOUR`/`NOTE`/
    `SUBM` record and the matching `1 OBJE`/`1 SOUR` sub-lines, and no kept
    record carries a reference to a dropped record.
  - **`--renumber-ids`**: contiguous `@I1@..@In@`/`@F1@..@Fm@` with all
    cross-references rewritten; idempotent no-op when already contiguous.
  - **`--report PATH` / `--no-report`**: per-person audit CSV (on by
    default) with original name/sex/birth/death, estimate + confidence +
    note, private yes/no and final name — one row per input individual.
  - **`--max-depth`** (anchor depth for estimation, default 3) and
    **`--encoding auto|utf-8|cp1252`** (input charset; output is always
    UTF-8, privacy mode normalises `HEAD/CHAR` to `UTF-8`).
  - Pointer suffix: each private record carries its pointer on a `REFN`
    line (opt-out `--no-uuid-suffix`); the name stays a clean, re-importable
    GEDCOM name.
  - Post-validation safety net: the CLI validates its own output with
    `gedwerk.analyze.validate` and exits `1` on `E_*` findings; the output
    file is still written so it can be inspected.
  - Idempotent end-to-end (byte-identical double runs, with and without
    suffix/renumber/estimation); logging carries counts and codes only,
    never names or dates.
- **`gedwerk.analyze`** — read-only inspection and validation. Console
  script `gedwerk-analyze` (also `python -m gedwerk.analyze`).
  - `stats` (default): counts, sex breakdown, birth/death year ranges,
    name-missing, orphans, birth-date precision.
  - `validate`: structural codes (`E_MISS_HEAD`, `E_DUP_HEAD`, `E_DUP_PTR`,
    `E_DANG_REF`, `E_DEAT_BEFORE_BIRT`) and chronology codes
    (`W_MISSING_TRLR`, `W_DUP_INDI`, `W_ASYM_LINK`, `W_CHILD_BEFORE_PARENT`,
    `W_PARENT_TOO_YOUNG`/`_OLD`, `W_LIFESPAN_GT_110`,
    `W_MARR_BEFORE_SPOUSE_BIRTH`, `W_BAD_SEX`).
  - `--json`, `--quiet`, `--lenient`, `--encoding`; exit codes
    0 / 1 (error-severity findings) / 2 (usage / not-GEDCOM).
- **`gedwerk.diff`** — read-only, *identity-based* INDI/FAM diff between
  two GEDCOM files. Console script `gedwerk-diff` (also
  `python -m gedwerk.diff`).
  - Individuals matched by (`name`, birth year) — case/whitespace-
    insensitive; families by their spouses' identities — so pointer
    renumbering is not noise.
  - Individual fields: `name`, `sex`, `birth`, `death`; family fields:
    `MARR` date, children. Buckets: `added` / `removed` / `changed`.
  - An anonymized rename (source vs anonymize output) collapses to a single
    `changed` entry, not remove+add (matched by the initials of the old
    name).
  - `--json`, `--exit-code` (1 on a real diff); exit codes 0 / 1 / 2.
- **`gedwerk.viz`** — read-only 2-page A4 PDF deep-insights report about an
  anonymization run (source GEDCOM + its audit CSV). Console script
  `gedwerk-viz` (also `python -m gedwerk.viz`).
  - Page 1: KPI banner + definitions table, sex-breakdown bar,
    birth-year / age-at-death / parent-child-gap histograms.
  - Page 2: estimation-outcome matrix + legend, confidence × prior-column
    matrix, learned-prior gate panel, validation findings table, dynamic
    Summary, Methodik paragraph, footer with title, source SHA-256,
    timestamp, version.
  - `reportlab` used solely here; the pure data layer (`data.py`) is
    `reportlab`-free.
  - `-o/--output`, `--title`, `--no-hash`, `--now-utc`, `--encoding`;
    exit codes 0 / 2.
- **`gedwerk.core`** — pure, GEDCOM-free helpers: `dates` (`extract_year`,
  partial-year → oldest possible year), `names` (`to_initials`,
  `to_initials_parts`, `strip_pointer_suffix`), `birthyear` (anchor/estimate
  model, `estimate()`, `cohort_stats`, `coarse_estimate`, `best_guess`),
  `lifespan` (era/sex-aware death→birth inversion), `ageprior` (learned gap
  distributions, gates, `refine_anchor`).
- **Encoding handling** (`--encoding auto|utf-8|cp1252` on all four CLIs,
  default `auto`): BOM-aware UTF-8 with CP1252 fallback so `1 CHAR ANSI`
  (CP1252) files parse instead of raising `UnicodeDecodeError`. Pure helper
  `gedwerk.core.io` (`decode_gedcom_bytes` / `load_gedcom_text`).
- **GitHub Actions CI** (`.github/workflows/ci.yml`): Python 3.9–3.12 matrix
  on push/PR running `make check` (pytest, ruff, mypy), console-script
  smoke tests, and an sdist+wheel build with `twine check`.
- **Release workflow** (`.github/workflows/release.yml`): on `v*` tags,
  verifies the tag matches `__version__` and `CHANGELOG.md`, runs the full
  suite, builds sdist+wheel, checks the metadata, and uploads to PyPI via
  twine (`PYPI_USERNAME`/`PYPI_PASSWORD` secrets).
- **Makefile**: `make bootstrap` (venv + runtime + dev deps + package),
  `make check` (the single gate: pytest + ruff + format + mypy),
  `make dist`, `make publish` (PyPI) / `make publish-test` (TestPyPI),
  `make clean`.
- Test suite (pytest) covering privacy rules, age boundaries, sensitive
  sweep, reference integrity, pipeline ordering, idempotency, GEDCOM
  round-trips, the audit CSV, the delta mode, encoding handling, and all
  four CLIs.
