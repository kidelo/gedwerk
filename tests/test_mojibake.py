"""Tests for ``gedwerk.core.mojibake`` — double-encoding detection/repair."""

from __future__ import annotations

from gedwerk.core.mojibake import fix_mojibake, looks_mojibake


def test_looks_mojibake_true():
    # UTF-8 "Müller" bytes read as CP1252 -> "MÃ¼ller".
    text = "Müller".encode().decode("cp1252")
    assert looks_mojibake(text) is True


def test_looks_mojibake_false():
    text = "Müller"
    assert looks_mojibake(text) is False


def test_looks_mojibake_empty():
    assert looks_mojibake("") is False


def test_looks_mojibake_false_clean():
    # Plain ASCII never looks like mojibake.
    assert looks_mojibake("Hello World") is False


def test_fix_mojibake_repair():
    garbled = "Müller".encode().decode("cp1252")
    assert fix_mojibake(garbled) == "Müller"


def test_fix_mojibake_idempotent():
    garbled = "Müller".encode().decode("cp1252")
    fixed = fix_mojibake(garbled)
    assert fix_mojibake(fixed) == fixed
    assert looks_mojibake(fixed) is False


def test_fix_mojibake_clean_untouched():
    assert fix_mojibake("Hello") == "Hello"


def test_fix_mojibake_handles_non_encodable():
    # A string with chars that have no CP1252 bytes stays untouched.
    assert fix_mojibake("Hello 你好") == "Hello 你好"
