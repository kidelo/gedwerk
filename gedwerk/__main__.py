"""Support ``python -m gedwerk`` — list the toolkit features.

Each feature has its own entry point; run one of those directly:

    gedwerk-anonymize   (or: python -m gedwerk.anonymize in.ged out.ged)
    gedwerk-analyze     (or: python -m gedwerk.analyze in.ged)
    gedwerk-diff        (or: python -m gedwerk.diff old.ged new.ged)
"""

from __future__ import annotations

USAGE = """\
gedwerk — a collection of GEDCOM helper tools.

  anonymize   protect living people            gedwerk-anonymize
  analyze     inspect & validate a file        gedwerk-analyze
  diff        structured INDI/FAM diff         gedwerk-diff

See each feature's --help for its options.
"""

if __name__ == "__main__":
    import sys

    sys.stdout.write(USAGE)
