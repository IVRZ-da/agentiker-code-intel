"""Regressionstests Runde 46, Welle 6a — R45-A-02, R45-B-08, R45-A-04.

- A-02: im Text-Fallback war `files_scanned` die Zahl der *Treffer*dateien; ein
  Lauf ohne Treffer behauptete "0 gescannt".
- B-08: nach einem Rollback widersprachen sich `files_changed` (3) und
  `files_actually_changed` (0); `changes_applied` zaehlte zurueckgenommene
  Treffer mit.
- A-04: das Nachlauf-Gate pruefte alle Dateien mit der einen `language`-Angabe
  des Laufs — bei gemischtsprachigen Baeumen falsch.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


@pytest.fixture
def fallback(monkeypatch):
    monkeypatch.setenv("CODE_INTEL_NO_AST_GREP", "1")


def _run(**kwargs):
    from code_intel.tools.batch import code_batch_refactor_tool

    out = code_batch_refactor_tool(**kwargs)
    return json.loads(out) if isinstance(out, str) else out


def test_fallback_files_scanned_counts_candidates(tmp_path: Path, fallback):
    tree = tmp_path / "t"
    tree.mkdir()
    for name in ("a.py", "b.py", "c.py"):
        (tree / name).write_text("x = 1\n", encoding="utf-8")
    data = _run(path=str(tree), pattern="zzz_nichts_da", rewrite="x", dry_run=True)
    assert data["total_matches"] == 0, data
    # drei Kandidaten gescannt, nicht null
    assert data["files_scanned"] == 3, data


def test_fallback_files_scanned_ignores_foreign_files(tmp_path: Path, fallback):
    tree = tmp_path / "t"
    tree.mkdir()
    (tree / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tree / "NOTES.md").write_text("x = 1\n", encoding="utf-8")
    data = _run(path=str(tree), pattern="zzz", rewrite="x", dry_run=True)
    assert data["files_scanned"] == 1, data


def test_broken_fallback_payload_counts_consistently(tmp_path: Path, fallback):
    tree = tmp_path / "t"
    tree.mkdir()
    for name in ("a.py", "b.py"):
        (tree / name).write_text("def f():\n    return 1\n", encoding="utf-8")
    data = _run(path=str(tree), pattern="return 1", rewrite="return (1", dry_run=False)
    assert data["status"] == "partial", data
    assert data["files_restored"] == 2, data
    # beide zurueckgenommen: nichts ist geaendert
    assert data["files_changed"] == 0, data
    assert data["changes_applied"] == 0, data
    assert data["files_actually_changed"] == 0, data
    # der Originalzustand steht wieder
    assert (tree / "a.py").read_text(encoding="utf-8") == "def f():\n    return 1\n"


def test_gate_uses_language_per_file(tmp_path: Path, fallback):
    """Eine .js-Datei in einem Lauf mit language='python' darf nicht als
    Python-Fehler gelten."""
    tree = tmp_path / "t"
    tree.mkdir()
    js = tree / "b.js"
    js.write_text("const x = 1;\n", encoding="utf-8")
    data = _run(
        path=str(tree),
        pattern="const x = 1;",
        rewrite="const x = 2;",
        language="python",
        dry_run=False,
    )
    assert "parse_errors" not in data or not data["parse_errors"], data
    assert js.read_text(encoding="utf-8") == "const x = 2;\n"
