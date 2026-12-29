"""Runde 55 — R55-06: CR-only-Dateien: Lesepfade lieferten ueberall Zeile 1.

``extract_symbols`` (tools/symbols.py, tools/symbols_extractor.py) und der
Call-Graph parsten die rohe CR-Quelle; tree-sitter zaehlt Zeilen nur an ``\\n``.
``code_document_symbols`` las ``selectionRange`` — pylsp antwortet aber mit
SymbolInformation (``location.range``), jedes Symbol stand auf Zeile 1.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


def _cr(text: str) -> bytes:
    return text.replace("\n", "\r").encode("utf-8")


def _need_tree_sitter() -> None:
    pytest.importorskip("tree_sitter", reason="tree-sitter not installed")


SRC = "def a():\n    return b()\n\ndef b():\n    return 1\n"


def test_extract_symbols_cr_only_lines():
    _need_tree_sitter()
    from code_intel.tools.symbols import extract_symbols

    syms = extract_symbols(_cr(SRC), "python")
    got = [(s["name"], s["line"], s["end_line"]) for s in syms]
    assert got == [("a", 1, 2), ("b", 4, 5)], got


def test_extract_symbols_lf_control_unchanged():
    _need_tree_sitter()
    from code_intel.tools.symbols import extract_symbols

    syms = extract_symbols(SRC.encode("utf-8"), "python")
    got = [(s["name"], s["line"], s["end_line"]) for s in syms]
    assert got == [("a", 1, 2), ("b", 4, 5)], got


def test_extract_symbols_crlf_control():
    _need_tree_sitter()
    from code_intel.tools.symbols import extract_symbols

    syms = extract_symbols(SRC.replace("\n", "\r\n").encode("utf-8"), "python")
    got = [(s["name"], s["line"]) for s in syms]
    assert got == [("a", 1), ("b", 4)], got


def test_extractor_zwilling_cr_only_lines():
    _need_tree_sitter()
    from code_intel.tools.symbols_extractor import extract_symbols

    syms = extract_symbols(_cr(SRC), "python")
    got = [(s["name"], s["line"], s["end_line"]) for s in syms]
    assert got == [("a", 1, 2), ("b", 4, 5)], got


def test_call_graph_cr_only_lines(tmp_path: Path):
    _need_tree_sitter()
    from code_intel._call_graph import call_graph_db_path, ensure_call_graph
    import sqlite3

    proj = tmp_path / "cr"
    proj.mkdir()
    (proj / "m.py").write_bytes(_cr(SRC))
    stats = ensure_call_graph(proj)
    assert stats.get("files") == 1, stats
    con = sqlite3.connect(str(call_graph_db_path(proj)))
    try:
        defs = con.execute("SELECT name, line, end_line FROM defs ORDER BY line").fetchall()
        calls = con.execute("SELECT src_name, dst_name, line FROM calls").fetchall()
    finally:
        con.close()
    assert defs == [("a", 1, 2), ("b", 4, 5)], defs
    assert calls == [("a", "b", 2)], calls


# --- document_symbols: SymbolInformation (location.range) -------------------


class _FakeBridge:
    command = "pylsp"

    def __init__(self):
        self.calls = []

    def ensure_initialized(self):
        return True

    def document_symbols(self, path):
        return [
            {
                "name": "a", "kind": 12,
                "location": {
                    "uri": "file:///x.py",
                    "range": {"start": {"line": 0, "character": 0},
                              "end": {"line": 2, "character": 0}},
                },
            },
            {
                "name": "b", "kind": 12,
                "location": {
                    "uri": "file:///x.py",
                    "range": {"start": {"line": 3, "character": 0},
                              "end": {"line": 5, "character": 0}},
                },
            },
        ]


class _FakeManager:
    def __init__(self, bridge):
        self._bridge = bridge

    def get_bridge(self, lang, path):
        return self._bridge


def test_document_symbols_reads_location_range_when_selection_range_missing(
    monkeypatch, tmp_path: Path
):
    from code_intel.lsp import tools_core

    target = tmp_path / "m.py"
    target.write_text(SRC, encoding="utf-8")
    monkeypatch.setattr(tools_core, "get_lsp_manager", lambda: _FakeManager(_FakeBridge()))
    out = _json(tools_core.code_document_symbols_tool(str(target)))
    assert out["status"] == "ok", out
    assert [(s["name"], s["line"]) for s in out["symbols"]] == [("a", 1), ("b", 4)], out
