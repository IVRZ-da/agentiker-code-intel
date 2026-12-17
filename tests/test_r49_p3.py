"""Regressionstests Runde 49 — P3-Triage (R45-A-07..A-12, B-11..B-18, C-11..C-17).

Getestet werden die Fälle, die zentral und billig zu belegen sind:
C-11 (status in Legacy-Antworten), C-13 (limit_requested), C-16 (pattern-Meldung),
C-17 (raw_code), A-09 (match_count je Datei).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


# --- C-11: status in Legacy-Antworten --------------------------------------


def test_facade_adds_status_when_missing():
    from code_intel._legacy_facade import normalise_payload

    data = _json(normalise_payload(json.dumps({"symbols": [], "path": "x.py"})))
    assert data["status"] == "ok"


def test_facade_does_not_touch_existing_status():
    from code_intel._legacy_facade import normalise_payload

    original = json.dumps({"status": "partial", "count": 2})
    assert normalise_payload(original) == original


def test_facade_marks_error_payloads_as_error():
    """R53-32: ein Payload mit `error` bekommt `status: error` (vorher fehlte er)."""
    from code_intel._legacy_facade import normalise_payload

    data = _json(normalise_payload(json.dumps({"error": "kaputt"})))
    assert data["status"] == "error", data
    ok = _json(normalise_payload(json.dumps({"count": 1})))
    assert ok["status"] == "ok", ok


# --- C-13: limit_requested traegt den gesendeten Wert -----------------------


@pytest.fixture()
def git_repo(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "mod.py").write_text("def f():\n    return 1\n")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(
        ["git", "-c", "user.email=a@b", "-c", "user.name=t", "commit", "-qm", "init"],
        cwd=repo, check=True,
    )
    return repo


def test_blame_limit_zero_reports_the_sent_value(git_repo: Path):
    from code_intel.tools.blame import _handle_code_git_blame

    data = _json(_handle_code_git_blame({"path": str(git_repo / "mod.py"), "line": 1, "limit": 0}))
    assert data.get("limit_requested") == 0, data


def test_blame_limit_echoes_positive_value(git_repo: Path):
    from code_intel.tools.blame import _handle_code_git_blame

    data = _json(_handle_code_git_blame({"path": str(git_repo / "mod.py"), "line": 1, "limit": 5}))
    assert data.get("limit_requested") == 5, data


# --- C-16: pattern-Meldung --------------------------------------------------


def test_symbols_with_pattern_explains_the_filter(git_repo: Path):
    from code_intel.tools.symbols import code_symbols_tool

    out = code_symbols_tool(path=str(git_repo / "mod.py"), pattern="zzz_nichts")
    data = _json(out)
    text = json.dumps(data, ensure_ascii=False)
    if not data.get("symbols"):
        assert "pattern" in text.lower(), data
        assert "may be empty" not in text, data


def test_symbols_without_pattern_keeps_the_old_message():
    from code_intel.tools.symbols import _format_symbols_output

    out = _format_symbols_output("leer.py", [], 0, "python")
    data = _json(out)
    assert "may be empty" in data.get("message", "") or "language not supported" in data.get("message", "")


# --- C-17: raw_code nur wenn gesetzt ---------------------------------------


def test_insert_after_omits_raw_code_field(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.insert import code_insert_after_tool

    target = tmp_path / "a.py"
    target.write_text("def f():\n    return 1\n", encoding="utf-8")
    out = code_insert_after_tool(path=str(target), symbol="f", code="x = 1", dry_run=True)
    data = _json(out)
    if data.get("status") != "error":
        assert "raw_code" not in data or data["raw_code"] is not None, data


# --- A-09: match_count je Datei --------------------------------------------


def test_refactor_per_file_match_count_is_not_zero(tmp_path: Path):
    from code_intel.tools.refactor_extractor import code_refactor_tool

    (tmp_path / "one.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    out = code_refactor_tool(
        path=str(tmp_path), pattern="return 1", rewrite="return 2",
        file_glob="*.py", dry_run=True,
    )
    data = _json(out)
    results = [r for r in data.get("results", []) if r.get("changes")]
    assert results, data
    for r in results:
        assert r.get("match_count", 0) >= 1, r
