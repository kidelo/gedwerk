"""Encoding-aware GEDCOM file loading (pure, no ``gedcom`` import).

``python-gedcom`` decodes every line as UTF-8, so CP1252/CP1250 files — the
default for GEDCOM 5.1 exports (``1 CHAR ANSI``) — raise
``UnicodeDecodeError``.  :func:`decode_gedcom_bytes` normalises any raw
GEDCOM bytes to UTF-8 (BOM handling, forced encoding, or an automatic
UTF-8-strict / CP1252 fallback) so the ``Parser`` always receives text it
can decode.
"""

from __future__ import annotations

from pathlib import Path

from .mojibake import fix_mojibake

ENCODINGS = ("auto", "utf-8", "cp1252")

_BOM_UTF8 = b"\xef\xbb\xbf"


def decode_gedcom_bytes(data: bytes, encoding: str = "auto") -> bytes:
    """Return *data* as UTF-8 bytes for the ``Parser``.

    ``encoding="auto"`` (default) strips a UTF-8 BOM and re-encodes from
    CP1252 when the bytes are not valid UTF-8.  ``"utf-8"`` and ``"cp1252"``
    force the respective decoding (a BOM is honoured either way);
    ``UnicodeDecodeError`` propagates when the forced decoding fails.
    """
    if encoding not in ENCODINGS:
        raise ValueError(f"encoding must be one of {ENCODINGS}, got {encoding!r}")
    if encoding == "auto":
        if data.startswith(_BOM_UTF8):
            return data[len(_BOM_UTF8) :]
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            return data.decode("cp1252").encode("utf-8")
        return data
    if encoding == "utf-8":
        if data.startswith(_BOM_UTF8):
            data = data[len(_BOM_UTF8) :]
        return data.decode("utf-8").encode("utf-8")
    # forced cp1252
    if data.startswith(_BOM_UTF8):
        data = data[len(_BOM_UTF8) :]
    return data.decode("cp1252").encode("utf-8")


def load_gedcom_text(path: Path, encoding: str = "auto") -> str:
    """Read *path* and return the GEDCOM text, decoded per *encoding*."""
    return decode_gedcom_bytes(path.read_bytes(), encoding).decode("utf-8")


def fix_mojibake_text(text: str) -> str:
    """Repair double-encoded text (Müller → MÃ¼ller) in a UTF-8 string."""
    return fix_mojibake(text)
