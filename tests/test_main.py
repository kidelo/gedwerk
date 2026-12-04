"""Tests for the ``python -m gedwerk`` toolkit entry point."""

from __future__ import annotations

import subprocess
import sys


def test_python_m_gedwerk_lists_features(tmp_path) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "gedwerk"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "gedwerk-anonymize" in result.stdout
    assert "gedwerk-analyze" in result.stdout
    assert "gedwerk-diff" in result.stdout


def test_python_m_gedwerk_anonymize_runs() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "gedwerk.anonymize", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "gedwerk-anonymize" in result.stdout


def test_python_m_gedwerk_analyze_runs() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "gedwerk.analyze", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "gedwerk-analyze" in result.stdout


def test_python_m_gedwerk_diff_runs() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "gedwerk.diff", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "gedwerk-diff" in result.stdout
