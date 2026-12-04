"""Double-encoding (mojibake) detection and repair for GEDCOM files (pure).

A GEDCOM file that was written as UTF-8 but *read* as CP1252 keeps its
garbled bytes: ``Müller`` becomes ``MÃ¼ller``.  ``python-gedcom`` decodes
the bytes as UTF-8 without complaint, so such a file parses cleanly yet stays
garbled.  :func:`looks_mojibake` detects this by attempting the standard
reverse round-trip (``text.encode("cp1252").decode("utf-8")``) and comparing
the result against the original.

This module never touches the tree — it is a pure, unit-testable string
helper.  It is *conservative*: text that is not clean UTF-8 bytes decoded as
CP1252 is never flagged, because it could just as well be an old CP1252 file
whose bytes were re-saved as CP1252.
"""

from __future__ import annotations

_REVERSE = "cp1252"


def looks_mojibake(text: str) -> bool:
    """Return ``True`` when *text* looks like double-encoded UTF-8 text.

    The check is the inverse of :func:`gedwerk.core.io.decode_gedcom_bytes`:
    *text* is encoded back to CP1252 (its raw bytes as decoded from CP1252)
    and then decoded as UTF-8.  When that succeeds and yields *different*
    text than the input, the input is almost certainly UTF-8 bytes that were
    misread as CP1252 (``Müller`` → ``MÃ¼ller``).
    """
    if not text:
        return False
    try:
        raw = text.encode(_REVERSE)
    except UnicodeEncodeError:
        # The text contains characters that have no CP1252 bytes — it cannot
        # be the product of reading UTF-8 bytes as CP1252, so it is clean.
        return False
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return decoded != text


def fix_mojibake(text: str) -> str:
    """Return *text* with double-encoding repaired, or *text* unchanged.

    When :func:`looks_mojibake` is ``True`` the repaired string is returned
    (``MÃ¼ller`` → ``Müller``); otherwise *text* is returned untouched.  This
    is idempotent: a repaired string no longer looks like mojibake, so a
    second call is a no-op.
    """
    if not looks_mojibake(text):
        return text
    return text.encode(_REVERSE).decode("utf-8")
