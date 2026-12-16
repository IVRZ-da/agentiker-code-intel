"""Runde 50, Welle A — R49-07/08 (Einrückung), R49-04/05 (Schalter, migration-Status),
R49-17 (fmt-Enum)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


# --- R49-07: String-Inhalt wird nicht mit-eingerückt ------------------------


def test_indent_block_keeps_string_content_columns():
    from code_intel.tools.ast_edit_tools.base import _indent_block

    code = 'def added(self):\n    """Doc.\n\nTEXT AT COLUMN 0\n    """\n    return 1'
    out = _indent_block(code, 4)
    lines = out.split("\n")
    assert lines[0] == "    def added(self):"
    assert "TEXT AT COLUMN 0" in out
    assert "    TEXT AT COLUMN 0" not in out


def test_indent_block_still_indents_code_lines():
    from code_intel.tools.ast_edit_tools.base import _indent_block

    out = _indent_block("def f():\n    return 1", 4)
    assert out == "    def f():\n        return 1"


# --- R49-08: Tab-Vorindent wird zu Spaces in einer Space-Datei --------------


def test_indent_block_converts_tab_indent_for_space_file():
    from code_intel.tools.ast_edit_tools.base import _indent_block

    out = _indent_block("\tdef added(self):\n\t\treturn 1", 4, pad_override="    ")
    assert "\t" not in out, out
    assert out.split("\n")[0] == "    def added(self):"
    # R52-16: Tab = 8 wie in _visual_width — relative Einrueckung 8 bleibt.
    assert out.split("\n")[1] == "            return 1"


def test_indent_block_keeps_tabs_for_tab_file():
    from code_intel.tools.ast_edit_tools.base import _indent_block

    out = _indent_block("\tdef added(self):\n\t\treturn 1", 1, pad_override="\t")
    assert out.startswith("\tdef added(self):"), out


# --- R49-04: NO_AST_GREP wird von refactor respektiert ---------------------


def test_refactor_reports_switch_instead_of_ignoring_it(tmp_path: Path, monkeypatch):
    from code_intel.tools.refactor_extractor import _code_refactor_single_file

    target = tmp_path / "a.py"
    target.write_text("def f():\n    return 1\n", encoding="utf-8")
    monkeypatch.setenv("CODE_INTEL_NO_AST_GREP", "1")
    result = _code_refactor_single_file(target, "return 1", "return 2", "python", True, 0)
    assert result.get("error"), result
    assert "CODE_INTEL_NO_AST_GREP" in result["error"]


# --- R49-05: migration ohne ast-grep -> error, nicht partial ----------------


def test_migration_with_switch_is_error_not_partial(tmp_path: Path, monkeypatch):
    from code_intel.tools.migration import code_migration_tool

    (tmp_path / "a.py").write_text("old_call(1)\n", encoding="utf-8")
    monkeypatch.setenv("CODE_INTEL_NO_AST_GREP", "1")
    out = code_migration_tool(
        path=str(tmp_path),
        rules=[{"pattern": "old_call($A)", "rewrite": "new_call($A)"}],
        dry_run=True,
    )
    data = _json(out)
    assert data.get("status") == "error", data
    assert "fallback" in json.dumps(data).lower() or "ast-grep" in json.dumps(data).lower()


# --- R49-17: fmt-Enum auch im Legacy-Pfad ----------------------------------


def test_fmt_validation_rejects_unknown_value():
    from code_intel._legacy_facade import unsupported_fmt

    out = unsupported_fmt({"fmt": "bogus_mode"})
    data = _json(out)
    assert data["status"] == "error"
    assert "bogus_mode" in data["error"]


@pytest.mark.parametrize("value", ["json", "panel", "text", "raw", None, ""])
def test_fmt_validation_accepts_known_values(value):
    from code_intel._legacy_facade import unsupported_fmt

    assert unsupported_fmt({"fmt": value}) is None
