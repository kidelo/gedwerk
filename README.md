# gedwerk

A toolkit of GEDCOM helper tools built on [`python-gedcom`](https://pypi.org/project/python-gedcom/) from PyPI. Parsing, tree manipulation and serialization are delegated to it; we never re-parse the file ourselves.

## 🚀 Features

gedwerk provides four core features to work with genealogical data:

| Feature | Purpose | CLI |
|---------|---------|-----|
| **anonymize** | Protect living people from personal data (strip names, dates, addresses) while keeping family tree structure intact | `gedwerk-anonymize` |
| **analyze** | Read-only inspection and validation: statistics, error detection, chronology checks | `gedwerk-analyze` |
| **export** | Flat CSV/JSON export of individuals and families for spreadsheet analysis | `gedwerk-analyze export` |
| **diff** | Compare two GEDCOM files by identity (name + birth year for individuals, spouses for families) | `gedwerk-diff` |
| **viz** | Render 2-page A4 PDF deep-insights report about anonymization runs (KPIs, histograms, confidence matrices) | `gedwerk-viz` |
| **mojibake** | Detect and repair double-encoded UTF-8 text (Müller → MÃ¼ller) | `gedwerk.core.mojibake` |

---

## 📋 Quick Start

### Prerequisites

- Python 3.10+
- `python-gedcom` package

### Installation

```bash
# Create venv without pip
python3 -m venv --without-pip .venv

# Install dependencies via system pip (not venv's pip)
python3 -m pip --python .venv/bin/python install -r requirements.txt
python3 -m pip --python .venv/bin/python install -r requirements-dev.txt

# Install the package itself
python3 -m pip --python .venv/bin/python install .
```

### Usage Example

```bash
# Anonymize a GEDCOM file
gedwerk-anonymize input.ged output.ged

# Validate a GEDCOM file
gedwerk-analyze input.ged validate

# Compare two files
gedwerk-diff old.ged new.ged

# Generate visualization report
gedwerk-viz source.ged audit.csv -o report.pdf

# Export individuals and families as CSV
gedwerk-analyze input.ged export --csv individuals.csv

# Export individuals as JSON
gedwerk-analyze input.ged export --json

# Repair double-encoded text
gedwerk-analyze input.ged --fix-mojibake
```

---

## 📦 Project Structure

```
gedwerk/
├── __init__.py              # Package entry point, __version__
├── core/                    # Shared GEDCOM helpers (pure Python)
│   ├── dates.py             # extract_year(), parse partial years
│   ├── names.py             # to_initials(), add_uuid_suffix()
│   ├── birthyear.py         # Anchor/Estimate dataclasses, estimation logic
│   ├── lifespan.py          # Era/sex-aware death→birth inversion
│   ├── ageprior.py          # Learned age-difference prior distributions
│   ├── mojibake.py          # Double-encoded text detection/repair
│   └── export.py            # Flat CSV/JSON export of individuals/families
├── anonymize/                # Anonymization pipeline
│   ├── pipeline.py          # Orchestration of transforms
│   ├── report.py            # Audit CSV generation
│   └── transforms/           # Individual record transformers
├── analyze/                  # Inspection & validation
├── diff/                     # Structured INDI/FAM comparison
├── viz/                      # PDF report rendering
├── py.typed                  # Type hints target
├── __main__.py               # `python -m gedwerk` entry point
└── examples/pedigree.ged    # Sample GEDCOM tree for testing
```

---

## 🛠️ Core Features Detailed

### Anonymize

Protects living people from personal data while preserving family tree connections.

**Default Mode (Privacy)**: Strips all sensitive tags from private individuals while keeping structural references.

**Annotation Mode**: 1:1 passthrough that reveals data without stripping anything, adding EST birth ranges and death markers.

**Delta Mode**: Prunes output to only changed records (annotate + `--changes-only`).

**Key Flags**:
- `--estimate-birth`: Estimate missing birth years from surrounding anchors
- `--prior auto|on|off`: Use learned age-difference prior for refined estimates
- `--max-depth N`: Anchor search depth for estimation (default 3)
- `--no-report` / `--report PATH`: Suppress the per-person audit CSV or redirect it
- `--renumber-ids`: Contiguous IDs in output (`@I1@..@In@`)
- `--encoding auto|utf-8|cp1252`: Input charset (default `auto`: UTF-8 with
  CP1252 fallback, BOM-aware). Output is always UTF-8; privacy mode sets
  `HEAD/CHAR UTF-8`.
- **Post-validation**: after the run, the output is validated
  (`gedwerk.analyze.validate`); structural errors make the CLI exit 1.

### Analyze

Read-only inspection and validation.

**Stats**: Count individuals/families, sex breakdown, birth/death year ranges, orphan records, precision analysis.

**Validate**: Detect structural issues (`E_*`: missing/duplicate `HEAD`,
duplicate pointers, dangling references, death-before-birth; `W_*`: missing
`TRLR`, duplicate living individuals, chronology errors) and chronology
warnings (child before parent, impossible ages). All CLIs accept
`--encoding auto|utf-8|cp1252` for input files.

**Export**: Flat CSV/JSON export of individuals and families for spreadsheet
analysis. Use `gedwerk-analyze input.ged export --csv output.csv` or
`--json` for JSON output.

**Fix Mojibake**: `--fix-mojibake` repairs double-encoded UTF-8 text
(`Müller` → `MÃ¼ller`) before parsing, so garbled names are restored.

### Diff

Compare two GEDCOM files by identity.

- **Matching Rules**: Individual = name (case/whitespace-insensitive) + birth year
- **Family Matching**: By spouses' identities
- **Output**: Added/Removed/Changed records with JSON and human-readable formats

### Viz

Generate deep-insights PDF report.

**Pages Include**:
1. KPI banner, sex breakdown bar, histograms (birth year, age-at-death, parent-child gaps)
2. Estimation-outcome matrix, confidence×prior-column matrix, validation findings table

**Input**: Source GEDCOM + audit CSV from anonymize run

---

## 📖 API Reference

### Anonymizer Pipeline

```python
from datetime import date
from gedwerk.anonymize.pipeline import Anonymizer
from gedcom.parser import Parser

# Basic anonymization
parser = Parser()
with open("input.ged", "rb") as fh:
    parser.parse(fh)

Anonymizer(now=date(2020, 1, 1), uuid_suffix=True).anonymize(parser.get_root_element())

# Output file
with open("output.ged", "w", encoding="utf-8", newline="") as fh:
    parser.save_gedcom(fh)
```

### Estimation Options

```python
Anonymizer(
    now=date(2020, 1, 1),
    estimate_birth=True,  # Enable birth year estimation
    min_confidence="low",  # "low"/"medium"/"high" threshold
    prior_mode="auto",  # Auto-gate refinement (default)
)
```

### Configuration Parameters

| Parameter | Default | Description |
|-----------|---------|-------------|
| `now` | `date.today()` | Reference date for age calculations |
| `uuid_suffix` | `True` | Write the pointer to a `REFN` line on private records |
| `estimate_birth` | `False` | Enable birth-year estimation |
| `min_confidence` | `"low"` | Confidence threshold for estimates |
| `max_depth` | `3` | Anchor search depth (generations away) |
| `prior_mode` | `"auto"` | Prior usage strategy |
| `max_age_parent` | auto | Parent age bounds for prior |
| `min_age_parent` | 1 | Parent age lower bound |

### Analyze API

```python
from gedwerk.analyze import collect_stats, validate

root = parser.get_root_element()
stats = collect_stats(root).to_dict()  # counts, sex breakdown, ranges
errors = validate(root).to_dict()  # E_*/W_* codes
```

### Diff API

```python
from gedwerk.diff import diff_roots

result = diff_roots(parse("old.ged"), parse("new.ged"))
for change in result.changed:
    print(change.kind, change.record)
```

---

## 🧪 Testing

The test suite covers all core functionality:

```bash
python3 -m pytest
```

**Test Categories**:
- Age boundary logic (99/100/101 years)
- Birth-date precision (full/approximate/partial)
- Sensitive data sweep (drop list, HEAD sanitization)
- Privacy rules (75-year living rule, orphan handling)
- Pointer suffix and renumbering behavior
- Idempotency (double-run byte-identical)
- Edge cases (empty names, partial years, no-birth assumptions)

**Test Files**:
- `tests/test_diff.py` - Diff feature tests
- `tests/test_analyze.py` - Analyze feature tests
- `tests/test_annotate.py` - Annotate mode tests
- `tests/test_pipeline.py` - Full pipeline integration
- `tests/test_core_dates.py` - Date parsing helpers
- `tests/test_names.py` - Name anonymization helpers

---

## 🤖 CI & Releases

- **CI** (`.github/workflows/ci.yml`): on every push and PR, Python 3.10–3.12
  runs the full suite (`make check`), smoke-tests all four console scripts,
  and (on one leg) builds the sdist+wheel with a `twine check`.
- **Release** (`.github/workflows/release.yml`): pushing a `v*` tag verifies
  that the tag, `gedwerk/__init__.py` and the `CHANGELOG.md` section all
  agree, runs the suite, builds the distributions and checks the metadata
  with `twine check`.
- Local distribution: `make dist` builds the sdist+wheel into `dist/`.

---

## 🐛 Troubleshooting

| Issue | Solution |
|-------|----------|
| **`parser.parse()` raises UnicodeDecodeError** | GEDCOM files may be UTF-8 with BOM or CP1252 (`1 CHAR ANSI`); all CLIs accept `--encoding auto` (default) which handles both |
| **Missing fields in output** | Check that input is valid GEDCOM 5.5 format |
| **Anonymized output has duplicate names** | Each private record carries its pointer on a `REFN` line (default on), which keeps identical names distinguishable; disable it with `--no-uuid-suffix` only when you want pure initials |
| **Estimation fails for all individuals** | File may lack sufficient anchors (parents, children, marriages) |
| **Visualization report missing data** | Audit CSV from anonymize must exist; run with `--estimate-birth` |

---

## 📊 License

Copyright © 2026 gedwerk contributors. This project is licensed under the
MIT License. See LICENSE for details.

---

## 🙏 Acknowledgments

- [`python-gedcom`](https://github.com/martinc/gedcom) - Core GEDCOM parsing library
- Destatis German cohort life tables - death-age prior calibration
