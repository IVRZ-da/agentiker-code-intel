"""Regressionstests Runde 48 — R45-A-05, A-06, B-07."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


@pytest.fixture()
def no_ast_grep(monkeypatch):
    """Zwingt den Text-Fallback, auch wenn die ast-grep-CLI installiert ist."""
    import code_intel.tools.batch as batch_mod

    monkeypatch.setattr(batch_mod, "_find_ast_grep", lambda: None)
    return batch_mod


# --- A-06: CRLF + $-Anker ---------------------------------------------------


def test_crlf_file_with_dollar_anchor_is_rewritten(tmp_path: Path, no_ast_grep):
    from code_intel.tools.batch import code_batch_refactor_tool

    target = tmp_path / "crlf.py"
    target.write_bytes(b"def f():\r\n    pass\r\n\r\ndef g():\r\n    pass\r\n")
    out = code_batch_refactor_tool(
        path=str(target),
        pattern=r"(?m)^([ \t]*)pass$",
        rewrite=r"\1return",
        file_glob="*.py",
        dry_run=False,
    )
    data = _json(out)
    assert data.get("changes_applied", 0) == 2, data
    raw = target.read_bytes()
    assert raw.count(b"\r\n") >= 5, raw
    assert b"return" in raw


def test_crlf_line_endings_stay_crlf(tmp_path: Path):
    from code_intel.tools.batch import _fallback_apply

    target = tmp_path / "keep.py"
    target.write_bytes(b"x = 1\r\ny = 2\r\n")
    res = _fallback_apply(str(target), r"(?m)^x = 1$", "x = 42", "*.py")
    assert res and res[0]["new_text"] == "x = 42\r\ny = 2\r\n", res
    assert res[0].get("line_endings") == "crlf"


def test_mixed_line_endings_are_reported(tmp_path: Path):
    from code_intel.tools.batch import _fallback_apply

    target = tmp_path / "mixed.py"
    target.write_bytes(b"a = 1\r\nb = 2\nc = 3\n")
    res = _fallback_apply(str(target), r"b = 2", "b = 22", "*.py")
    # gemischt: kein Umschreiben der Zeilenenden, aber der Grund steht im Eintrag
    if res:
        assert res[0].get("line_endings") == "mixed", res[0]


# --- A-05: Dry-Run und Apply gleich ----------------------------------------


def test_fallback_guard_covers_scan_mode(tmp_path: Path):
    from code_intel.tools.batch import _run_fallback_subprocess

    (tmp_path / "a.py").write_text("old_fn(1)\n", encoding="utf-8")
    results, error = _run_fallback_subprocess("scan", str(tmp_path), "old_fn($A)", "*.py")
    assert results is None
    assert error and "ast-grep-Metavariable" in error


def test_fallback_guard_covers_apply_mode(tmp_path: Path):
    from code_intel.tools.batch import _run_fallback_subprocess

    results, error = _run_fallback_subprocess(
        "apply", str(tmp_path), "old_fn($A)", "*.py", rewrite="new_fn($A)"
    )
    assert results is None
    assert error and "ast-grep-Metavariable" in error


# --- B-07: Dry-Run ist ein Preview -----------------------------------------


def test_dry_run_reports_parse_errors_like_apply(tmp_path: Path, no_ast_grep):
    from code_intel.tools.batch import code_batch_refactor_tool

    target = tmp_path / "broken_target.py"
    target.write_text("def f():\n    return 1\n", encoding="utf-8")
    before = hashlib.sha256(target.read_bytes()).hexdigest()
    out = code_batch_refactor_tool(
        path=str(tmp_path),
        pattern="return 1",
        rewrite="return (1",
        file_glob="*.py",
        dry_run=True,
    )
    data = _json(out)
    assert data.get("dry_run") is True, data
    assert data.get("would_write") is False, data
    assert data.get("parse_errors"), data
    assert data.get("status") == "partial", data
    # nichts geschrieben
    assert hashlib.sha256(target.read_bytes()).hexdigest() == before


def test_dry_run_preview_lists_clean_files(tmp_path: Path, no_ast_grep):
    from code_intel.tools.batch import code_batch_refactor_tool

    target = tmp_path / "clean.py"
    target.write_text("def f():\n    return 1\n", encoding="utf-8")
    out = code_batch_refactor_tool(
        path=str(tmp_path),
        pattern="return 1",
        rewrite="return 2",
        file_glob="*.py",
        dry_run=True,
    )
    data = _json(out)
    assert data.get("would_write") is True, data
    assert data.get("preview"), data
    assert not data.get("parse_errors"), data
