"""R35-W1: batch_refactor nennt die tatsaechlich geaenderten Dateien.

Vorher: scheiterte ast-grep mitten im Lauf (0444-Datei im Trefferset), meldete
der Fehlerpfad „es wurde nichts geaendert", obwohl die ersten Dateien bereits
geschrieben waren.
"""
from __future__ import annotations

import json
import os

import pytest

from code_intel.tools.batch import _find_ast_grep, _files_changed_since, _snapshot_files
from code_intel.tools.batch import code_batch_refactor_tool

FILES = ("a.py", "b.py", "z.py")


def _payload(result):
    return json.loads(result)


def _seed(directory):
    """a.py/b.py schreibbar, z.py unschreibbar — z.py sortiert zuletzt."""
    for name in FILES:
        (directory / name).write_text("def f():\n    return 1\n", encoding="utf-8")
    os.chmod(directory / "z.py", 0o444)


def _restore(directory):
    for name in FILES:
        path = directory / name
        if path.exists():
            os.chmod(path, 0o644)


# ── Helfer ────────────────────────────────────────────────────────────

def test_snapshot_and_diff_detect_changes(tmp_path):
    a = tmp_path / "a.py"
    b = tmp_path / "b.py"
    a.write_text("x = 1\n", encoding="utf-8")
    b.write_text("y = 2\n", encoding="utf-8")
    state = _snapshot_files([{"path": str(a)}, {"path": str(b)}, {"path": str(tmp_path / "fehlt.py")}])
    assert set(state) == {str(a), str(b)}
    a.write_text("x = 3\n", encoding="utf-8")
    assert _files_changed_since(state) == [str(a)]


def test_snapshot_tolerates_garbage():
    assert _snapshot_files(None) == {}
    assert _snapshot_files([1, {"path": ""}, "x"]) == {}


# ── Fehlerpfad ────────────────────────────────────────────────────────

@pytest.mark.skipif(not _find_ast_grep(), reason="ast-grep nicht installiert")
def test_failed_rewrite_is_consistent_with_the_filesystem(tmp_path):
    """Invariante: die Antwort beschreibt den Zustand, den ast-grep hinterlaesst.

    ast-grep bricht beim ersten unschreibbaren Kandidaten ab; je nach
    Dateireihenfolge sind dann 0..n Dateien bereits geaendert. Beides ist ok —
    die Antwort darf nur nicht mehr behaupten, es sei nichts passiert.
    """
    d = tmp_path / "tree"
    d.mkdir()
    _seed(d)
    try:
        out = _payload(code_batch_refactor_tool(
            path=str(d), pattern="return 1", rewrite="return 2",
            file_glob="*.py", dry_run=False,
        ))
    finally:
        _restore(d)

    changed = sorted(p.name for p in d.glob("*.py") if "return 2" in p.read_text(encoding="utf-8"))
    text = json.dumps(out, ensure_ascii=False)

    if changed:
        assert out.get("status") == "partial", out
        assert out.get("files_actually_changed") == len(changed), out
        listed = sorted(os.path.basename(p) for p in out.get("files_changed_by_failed_run", []))
        assert listed == changed, out
        assert "es wurde nichts geändert" not in text
    else:
        assert out.get("status") == "error", out
        assert "keine Datei wurde geaendert" in text, out


def test_partial_branch_names_the_files(tmp_path):
    """Teilwrite-Zweig: a.py/b.py werden geschrieben, z.py (0444) scheitert danach."""
    d = tmp_path / "half"
    d.mkdir()
    _seed(d)
    try:
        out = _payload(code_batch_refactor_tool(
            path=str(d), pattern="return 1", rewrite="return 2",
            file_glob="*.py", dry_run=False,
        ))
    finally:
        _restore(d)

    changed = sorted(p.name for p in d.glob("*.py") if "return 2" in p.read_text(encoding="utf-8"))
    if not changed:
        pytest.skip("ast-grep hat vor dem ersten Write abgebrochen (Reihenfolge-hostabhaengig)")
    assert out.get("status") == "partial", json.dumps(out, ensure_ascii=False)
    assert out.get("files_actually_changed") == len(changed), out
    listed = sorted(os.path.basename(f) for f in out.get("files_changed_by_failed_run", []))
    assert listed == changed, out
    assert "keine Datei wurde geaendert" not in json.dumps(out, ensure_ascii=False)



@pytest.mark.skipif(not _find_ast_grep(), reason="ast-grep nicht installiert")
def test_success_counts_real_changes(tmp_path):
    d = tmp_path / "ok"
    d.mkdir()
    (d / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (d / "b.py").write_text("def g():\n    return 1\n", encoding="utf-8")
    out = _payload(code_batch_refactor_tool(
        path=str(d), pattern="return 1", rewrite="return 2",
        file_glob="*.py", dry_run=False,
    ))
    assert out.get("status") == "ok", out
    assert out.get("files_actually_changed") == 2, out
    assert (d / "a.py").read_text(encoding="utf-8").count("return 2") == 1
    assert (d / "b.py").read_text(encoding="utf-8").count("return 2") == 1
