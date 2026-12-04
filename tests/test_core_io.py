"""Tests for ``gedwerk.core.io`` — encoding-aware GEDCOM byte decoding."""

from __future__ import annotations

import pytest

from gedwerk.core.io import ENCODINGS, decode_gedcom_bytes, load_gedcom_text


def _ged(cp1252: bool = False) -> bytes:
    # "Müller" encoded in cp1252 carries the raw 0xFC byte (ü) that UTF-8
    # decoding would reject — the exact case the auto-fallback covers.
    text = "0 @I1@ INDI\n1 NAME Anna /Müller/\n0 TRLR\n"
    return text.encode("cp1252") if cp1252 else text.encode("utf-8")


def test_auto_plain_utf8_passthrough() -> None:
    data = "0 @I1@ INDI\n1 NAME Anna /Müller/\n0 TRLR\n".encode()
    assert decode_gedcom_bytes(data) == data


def test_auto_ascii_passthrough() -> None:
    data = b"0 HEAD\n1 GEDC\n0 TRLR\n"
    assert decode_gedcom_bytes(data) == data


def test_auto_utf8_bom_stripped() -> None:
    data = b"\xef\xbb\xbf" + b"0 HEAD\n"
    assert decode_gedcom_bytes(data) == b"0 HEAD\n"


def test_auto_cp1252_fallback_reencodes_utf8() -> None:
    data = _ged(cp1252=True)
    assert b"\xfc" in data  # cp1252 ü
    out = decode_gedcom_bytes(data)
    assert "Müller".encode() in out
    out.decode("utf-8")  # decodes cleanly


def test_forced_utf8_strips_bom() -> None:
    data = b"\xef\xbb\xbf" + b"0 TRLR\n"
    assert decode_gedcom_bytes(data, "utf-8") == b"0 TRLR\n"


def test_forced_utf8_rejects_cp1252() -> None:
    with pytest.raises(UnicodeDecodeError):
        decode_gedcom_bytes(_ged(cp1252=True), "utf-8")


def test_forced_cp1252_decodes() -> None:
    out = decode_gedcom_bytes(_ged(cp1252=True), "cp1252")
    assert "Müller".encode() in out


def test_forced_cp1252_strips_utf8_bom() -> None:
    data = b"\xef\xbb\xbf" + "0 TRLR\n".encode("cp1252")
    assert decode_gedcom_bytes(data, "cp1252") == b"0 TRLR\n"


def test_unknown_encoding_rejected() -> None:
    with pytest.raises(ValueError):
        decode_gedcom_bytes(b"0 TRLR\n", "latin-1")
    assert ENCODINGS == ("auto", "utf-8", "cp1252")


def test_load_gedcom_text(tmp_path) -> None:
    p = tmp_path / "in.ged"
    p.write_bytes(_ged(cp1252=True))
    text = load_gedcom_text(p)
    assert "Müller" in text
    assert load_gedcom_text(p, "cp1252") == text
