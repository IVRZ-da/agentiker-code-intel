"""Runde 54, Welle 1 — R54-01: CR-only-Zeilenenden (`\\r`, klassisches Mac).

Regressionstests fuer `references/bughunt-runde54.md` R54-01. Vorher parste
tree-sitter CR-only-Dateien als EINE Zeile: ``replace_body`` loeschte den Rest
der Datei, ``safe_delete`` die ganze Datei, ``format``/``batch``/``migration``
mischten LF ein, ``rename`` zaehlte 1 Zeile.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


def _cr(text: str) -> bytes:
    return text.replace("\n", "\r").encode("utf-8")


def _need_ast_grep() -> None:
    from code_intel.tools import batch

    if batch._find_ast_grep() is None:
        pytest.skip("ast-grep CLI nicht installiert")


def _need_tree_sitter() -> None:
    pytest.importorskip("tree_sitter", reason="tree-sitter not installed")


# --- Erkennung ---------------------------------------------------------------


def test_detect_newline_recognises_cr_only():
    from code_intel.tools.ast_edit_tools.base import _detect_newline

    assert _detect_newline(b"a\rb\r") == "\r"
    assert _detect_newline(b"a\r\nb\r\n") == "\r\n"
    assert _detect_newline(b"a\nb\n") == "\n"
    assert _detect_newline(b"a\nb\nc\r\nd\r\n") == "\r\n"  # CRLF >= LF -> CRLF
    assert _detect_newline(b"a\re\rf\rg\rh\r") == "\r"      # CR strikt dominant
    assert _detect_newline(b"a\re\rf\ng\nh\ni\n") == "\n"   # CR dominiert nicht -> LF


def test_detect_newline_text_matches_bytes_variant():
    from code_intel._offsets import detect_newline_text
    from code_intel.tools.ast_edit_tools.base import _detect_newline

    for sample in (b"a\rb\r", b"a\r\nb\r\n", b"a\nb\n", b"a\nb\nc\nd\re\r", b"x"):
        assert detect_newline_text(sample.decode("latin-1")) == _detect_newline(sample)


# --- replace_body ------------------------------------------------------------


def test_replace_body_cr_only_keeps_following_code_and_endings(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    target = tmp_path / "m.py"
    target.write_bytes(_cr("def target(x):\n    return x\n\ndef after():\n    return 2\n"))
    out = _json(code_replace_body_tool(
        str(target), "target", "def target(x):\n    return 9", dry_run=False,
    ))
    assert out["status"] == "ok", out
    data = target.read_bytes()
    assert b"\n" not in data, data
    assert data == _cr("def target(x):\n    return 9\n\ndef after():\n    return 2\n"), data
    compile(data.decode("utf-8"), "m.py", "exec")


def test_replace_body_cr_only_keeps_following_code_with_decorator(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    target = tmp_path / "m.py"
    target.write_bytes(_cr("@dec\ndef target(x):\n    return x\n\ndef after():\n    return 2\n"))
    out = _json(code_replace_body_tool(
        str(target), "target", "def target(x):\n    return 9", dry_run=False,
    ))
    assert out["status"] == "ok", out
    data = target.read_bytes()
    assert data == _cr("@dec\ndef target(x):\n    return 9\n\ndef after():\n    return 2\n"), data


# --- safe_delete -------------------------------------------------------------


def test_safe_delete_cr_only_removes_only_the_symbol(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools.ast_edit_tools.safe_delete import code_safe_delete_tool

    target = tmp_path / "m.py"
    target.write_bytes(_cr("def target(x):\n    return x\n\ndef after():\n    return 2\n"))
    out = _json(code_safe_delete_tool(str(target), "target", dry_run=False, force=True))
    assert out["status"] == "ok", out
    data = target.read_bytes()
    assert b"\n" not in data, data
    assert data == _cr("def after():\n    return 2\n"), data


# --- insert ------------------------------------------------------------------


def test_insert_before_cr_only_keeps_endings_and_following_code(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools.ast_edit_tools.insert import code_insert_before_tool

    target = tmp_path / "m.py"
    target.write_bytes(_cr("def target(x):\n    return x\n\ndef after():\n    return 2\n"))
    out = _json(code_insert_before_tool(
        str(target), "after", "def ins():\n    return 1", dry_run=False,
    ))
    assert out["status"] == "ok", out
    data = target.read_bytes()
    assert b"\n" not in data, data
    assert compile(data.decode("utf-8"), "m.py", "exec")
    text = data.decode("utf-8")
    assert text.index("def ins") < text.index("def after")


def test_insert_after_cr_only_places_after_symbol_without_mixing(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools.ast_edit_tools.insert import code_insert_after_tool

    target = tmp_path / "m.py"
    target.write_bytes(_cr("def target(x):\n    return x\n\ndef after():\n    return 2\n"))
    out = _json(code_insert_after_tool(
        str(target), "target", "def ins():\n    return 1", dry_run=False,
    ))
    assert out["status"] == "ok", out
    data = target.read_bytes()
    assert b"\n" not in data, data
    text = data.decode("utf-8")
    assert text.index("def target") < text.index("def ins") < text.index("def after")
    assert compile(text, "m.py", "exec")


# --- move --------------------------------------------------------------------


def test_move_from_cr_only_source_to_lf_target(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools.ast_edit_tools.move import code_move_tool

    src = tmp_path / "s.py"
    tgt = tmp_path / "t.py"
    src.write_bytes(_cr("def helper(x):\n    return x\n\ndef stay():\n    return 1\n"))
    tgt.write_bytes(b"def existing():\n    return 0\n")
    out = _json(code_move_tool(str(src), "helper", str(tgt), dry_run=False))
    assert out["status"] == "ok", out
    src_data = src.read_bytes()
    tgt_data = tgt.read_bytes()
    assert b"\n" not in src_data, src_data
    assert src_data == _cr("def stay():\n    return 1\n"), src_data
    # Ziel bleibt LF (kein CR eingeschleppt)
    assert b"\r" not in tgt_data, tgt_data
    assert b"def helper" in tgt_data and b"def existing" in tgt_data


def test_move_between_cr_only_files_keeps_cr(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools.ast_edit_tools.move import code_move_tool

    src = tmp_path / "s.py"
    tgt = tmp_path / "t.py"
    src.write_bytes(_cr("def helper(x):\n    return x\n\ndef stay():\n    return 1\n"))
    tgt.write_bytes(_cr("def existing():\n    return 0\n"))
    out = _json(code_move_tool(str(src), "helper", str(tgt), dry_run=False))
    assert out["status"] == "ok", out
    tgt_data = tgt.read_bytes()
    assert b"\n" not in tgt_data, tgt_data
    assert tgt_data == _cr("def existing():\n    return 0\n\ndef helper(x):\n    return x\n"), tgt_data


# --- format CLI-Fallback -----------------------------------------------------


def test_format_cli_fallback_restores_cr_only(tmp_path: Path, monkeypatch):
    _need_tree_sitter()
    from code_intel.lsp.tools_handler import _try_cli_formatter

    target = tmp_path / "m.py"
    target.write_bytes(_cr("x=1\ndef f( a,b ):\n  return a+b\n"))

    class _Result:
        returncode = 0
        stdout = "x = 1\ndef f(a, b):\n  return a + b\n"
        stderr = ""

    monkeypatch.setattr("subprocess.run", lambda *a, **k: _Result())
    out = _json(_try_cli_formatter(str(target), "py", dry_run=False))
    assert out["status"] == "ok", out
    assert out.get("applied") is True, out
    data = target.read_bytes()
    assert b"\n" not in data, data
    assert data == _cr("x = 1\ndef f(a, b):\n  return a + b\n"), data


# --- refactor (ast-grep-py) --------------------------------------------------


def test_refactor_cr_only_preserves_line_endings(tmp_path: Path):
    pytest.importorskip("ast_grep_py")
    _need_tree_sitter()
    from code_intel.tools.refactor_extractor import code_refactor_tool

    target = tmp_path / "m.py"
    target.write_bytes(_cr("def f():\n    return old_name(1)\n\nx = 2\n"))
    out = _json(code_refactor_tool(
        str(target), pattern="old_name($A)", rewrite="new_name($A)", dry_run=False,
    ))
    assert out.get("applied") is True, out
    data = target.read_bytes()
    assert b"\n" not in data, data
    assert data == _cr("def f():\n    return new_name(1)\n\nx = 2\n"), data


# --- batch_refactor + migration ---------------------------------------------


def test_batch_refactor_cli_cr_only_keeps_cr(tmp_path: Path):
    _need_ast_grep()
    _need_tree_sitter()
    from code_intel.tools.batch import code_batch_refactor_tool

    target = tmp_path / "m.py"
    target.write_bytes(_cr("def f():\n    return old_name(1)\n"))
    out = _json(code_batch_refactor_tool(
        path=str(tmp_path), pattern="old_name($A)", rewrite="new_name(\n    $A\n)",
        dry_run=False, language="python", file_glob="**/*.py",
    ))
    assert out["status"] == "ok", out
    data = target.read_bytes()
    assert b"\n" not in data, data
    assert data == _cr("def f():\n    return new_name(\n    1\n)\n"), data


def test_migration_cr_only_keeps_cr(tmp_path: Path):
    pytest.importorskip("ast_grep_py")
    _need_tree_sitter()
    from code_intel.tools.migration import code_migration_tool

    target = tmp_path / "m.py"
    target.write_bytes(_cr("def f():\n    return old_name(1)\n"))
    out = _json(code_migration_tool(
        path=str(tmp_path), rules=[{"pattern": "old_name($A)", "rewrite": "new_name(\n    $A\n)"}],
        dry_run=False,
    ))
    assert out["status"] == "ok", out
    data = target.read_bytes()
    assert b"\n" not in data, data
    assert data == _cr("def f():\n    return new_name(\n    1\n)\n"), data


# --- rename (LSP-Workspace-Edit) -------------------------------------------


def test_lsp_line_starts_count_cr_only_lines():
    from code_intel.lsp.bridge.server import _line_starts

    starts = _line_starts("alpha = 1\rdef f():\r    return alpha\r")
    assert len(starts) == 4, starts
    assert starts == [0, 10, 19, 36], starts


def test_apply_edits_by_file_renames_in_cr_only_file(tmp_path: Path):
    from code_intel.lsp.bridge.server import _apply_edits_by_file

    target = tmp_path / "m.py"
    target.write_bytes(_cr("alpha = 1\ndef f():\n    return alpha\n"))
    res = _apply_edits_by_file({
        str(target): [{
            "range": {
                "start": {"line": 2, "character": 11},
                "end": {"line": 2, "character": 16},
            },
            "newText": "beta",
        }]
    })
    assert res and res[0]["status"] == "ok", res
    data = target.read_bytes()
    assert b"\n" not in data, data
    assert data == _cr("alpha = 1\ndef f():\n    return beta\n"), data
