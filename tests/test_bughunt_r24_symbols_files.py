"""R24-01..05: Symbole, Scan-Pfade, Guard.

Jeder Test schlaegt ohne den zugehoerigen Fix fehl.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))


def kinds(files_result):
    return {s["name"]: s["kind"] for f in files_result.get("results", []) for s in f["symbols"]}


def syms(path):
    from code_intel.tools.symbols import code_symbols_tool

    return json.loads(code_symbols_tool(path=str(path), _raw=True))


class TestTsKonstanten:
    """R24-01: nur Arrow-Functions waren Symbole."""

    def test_export_const_ist_ein_symbol(self, tmp_path: Path):
        f = tmp_path / "c.ts"
        f.write_text(
            "export const API_URL = '/api';\n"
            "export const CONFIG = { a: 1 };\n"
            "export function real(): void {}\n",
            encoding="utf-8",
        )
        got = kinds(syms(tmp_path))
        assert got.get("API_URL") == "variable"
        assert got.get("CONFIG") == "variable"
        assert got.get("real") == "function"

    def test_arrow_bleibt_funktion(self, tmp_path: Path):
        f = tmp_path / "a.ts"
        f.write_text("export const fn = () => 1;\n", encoding="utf-8")
        assert kinds(syms(tmp_path)).get("fn") == "function"

    def test_lokale_variable_flutet_nicht(self, tmp_path: Path):
        f = tmp_path / "l.ts"
        f.write_text(
            "export function f(): number {\n  const tmp = 1;\n  return tmp;\n}\n",
            encoding="utf-8",
        )
        got = kinds(syms(tmp_path))
        assert "tmp" not in got, got
        assert got.get("f") == "function"

    def test_javascript_let_und_var(self, tmp_path: Path):
        f = tmp_path / "c.js"
        f.write_text("let B = 2;\nvar C = 3;\n", encoding="utf-8")
        got = kinds(syms(tmp_path))
        assert got.get("B") == "variable"
        assert got.get("C") == "variable"


class TestGoKinds:
    """R24-03: @defs lag auf type_declaration statt type_spec."""

    def test_struct_und_interface(self, tmp_path: Path):
        f = tmp_path / "m.go"
        f.write_text(
            "package m\n\ntype T struct{ A int }\n\ntype I interface{ Do() }\n\ntype Alias = int\n",
            encoding="utf-8",
        )
        got = kinds(syms(tmp_path))
        assert got.get("T") == "struct", got
        assert got.get("I") == "interface", got
        assert got.get("Alias") == "type", got
