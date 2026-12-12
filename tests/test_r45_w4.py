"""Regressionstests Runde 45, Welle 4 — R45-B-02 und R45-A-03.

- R45-B-02: in einer Datei, die vor dem Edit nicht parste, prueft das Gate
  bewusst nicht (Reparaturpfad). Das war richtig, aber unsichtbar: ein Rewrite
  zertoerte zwei gueltige Funktionen und meldete `status ok` ohne Hinweis.
- R45-A-03: ohne `file_glob` schrieb der Text-Fallback in jede Datei des Baums
  (`.git/config`, `NOTES.md`); der ast-grep-Zweig fasst nur Quellcode an.
"""

from __future__ import annotations

from pathlib import Path

BROKEN = "def ok_one():\n    return 1\n\ndef broken(:\n    pass\n\ndef ok_two():\n    return 2\n"


def test_gate_skipped_is_reported_for_broken_original(tmp_path: Path):
    from code_intel.tools.refactor_extractor import _code_refactor_single_file

    target = tmp_path / "broken.py"
    target.write_text(BROKEN, encoding="utf-8")
    result = _code_refactor_single_file(target, "return $X", "return ($X", "python", False, 0)
    assert "gate_skipped" in result
    assert "did not parse" in result["gate_skipped"]
    assert "line 4" in result["gate_skipped"]
    # der Reparaturpfad bleibt offen — geschrieben wurde trotzdem
    assert result["applied"] is True
    assert "return (1" in target.read_text(encoding="utf-8")


def test_gate_skipped_absent_for_clean_original(tmp_path: Path):
    from code_intel.tools.refactor_extractor import _code_refactor_single_file

    target = tmp_path / "clean.py"
    target.write_text("def f():\n    return 1\n", encoding="utf-8")
    result = _code_refactor_single_file(target, "return $X", "return 2", "python", False, 0)
    assert "gate_skipped" not in result


def test_fallback_extensions_defaults_to_source_code():
    from code_intel.tools.batch import _fallback_extensions

    exts = _fallback_extensions(None)
    assert {".py", ".ts", ".go"} <= exts
    assert ".md" not in exts and ".ini" not in exts


def test_fallback_extensions_respects_explicit_glob():
    from code_intel.tools.batch import _fallback_extensions

    assert _fallback_extensions("**/*.md") == {".md"}


def test_batch_fallback_without_file_glob_touches_only_source(tmp_path: Path, monkeypatch):
    from code_intel.tools.batch import code_batch_refactor_tool
    import json

    monkeypatch.setenv("CODE_INTEL_NO_AST_GREP", "1")
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (tree / "NOTES.md").write_text("return 1\n", encoding="utf-8")
    (tree / "config.ini").write_text("return 1\n", encoding="utf-8")
    out = code_batch_refactor_tool(
        path=str(tree), pattern="return 1", rewrite="return 2", dry_run=False
    )
    payload = json.loads(out) if isinstance(out, str) else out
    assert (tree / "a.py").read_text(encoding="utf-8").count("return 2") == 1
    assert (tree / "NOTES.md").read_text(encoding="utf-8") == "return 1\n"
    assert (tree / "config.ini").read_text(encoding="utf-8") == "return 1\n"
    assert payload.get("files_changed") == 1
