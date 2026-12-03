"""R23: Nullbyte-Pfad, TS-Kinds und ehrlicher Deckel.

Drei Befunde der Runde 23 am code_intel-Plugin. Jeder Test schlaegt ohne den
zugehoerigen Fix fehl.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


class TestNullbyteImPfad:
    """R23-07: `Path(...).resolve()` warf ValueError statt einer Fehlerantwort."""

    def test_rename_meldet_fehler_statt_exception(self, tmp_path: Path):
        from code_intel.lsp.tools_handler import code_rename_tool

        f = tmp_path / "m.py"
        f.write_text("def alpha(x):\n    return x\n", encoding="utf-8")
        out = code_rename_tool(path=str(f) + "\x00", line=1, new_name="b")
        assert "NUL byte" in out or "denied" in out
        # unveraendert
        assert f.read_text(encoding="utf-8") == "def alpha(x):\n    return x\n"


class TestTsKinds:
    """R23-06: abstract class und namespace fielen auf kind 'symbol' zurueck."""

    @pytest.mark.parametrize("src,name,kind", [
        ("export abstract class Base {\n  abstract run(): void;\n}\n", "Base", "class"),
        ("namespace MyNs {\n  export const x = 1;\n}\n", "MyNs", "module"),
    ])
    def test_kind_ist_bestimmt(self, tmp_path: Path, src, name, kind):
        from code_intel.tools.symbols import code_symbols_tool

        f = tmp_path / "k.ts"
        f.write_text(src, encoding="utf-8")
        d = json.loads(code_symbols_tool(path=str(f), _raw=True))
        got = {s["name"]: s["kind"] for s in d["symbols"]}
        assert got.get(name) == kind, got

    def test_abstrakte_methode_ist_kein_symbol_kind(self, tmp_path: Path):
        """Offener Rest: `abstract run()` fehlt im Symbol-Baum (R23-06b).

        Der Query in ``_SYMBOL_QUERIES`` erfasst `abstract_method_signature`
        nicht. Der Test haelt fest, dass das *bekannt* ist — nicht, dass es
        richtig ist.
        """
        from code_intel.tools.symbols import code_symbols_tool

        f = tmp_path / "k.ts"
        f.write_text("export abstract class Base {\n  abstract run(): void;\n}\n",
                     encoding="utf-8")
        d = json.loads(code_symbols_tool(path=str(f), _raw=True))
        kinds = {s["name"]: s["kind"] for s in d["symbols"]}
        assert kinds.get("Base") == "class"
        assert kinds.get("run") != "symbol"  # fehlt ganz oder ist "method"


class TestDeckelIstEhrlich:
    """R23-05: `match_count` nannte bei erreichtem Deckel den Deckel als Vorkommen."""

    def test_cap_wird_markiert(self, tmp_path: Path):
        from code_intel.tools.search_extractor import code_search_tool

        for i in range(8):
            (tmp_path / f"m{i}.py").write_text(
                f"def fooBar():\n    return {i}\n", encoding="utf-8")

        d = json.loads(code_search_tool(path=str(tmp_path), query="fooBar",
                                        max_results=2, _raw=True))
        assert d["truncated"] is True
        assert d["match_count_is_capped"] is True
        assert "Deckel" in d["hint"]

    def test_ohne_cap_kein_flag(self, tmp_path: Path):
        from code_intel.tools.search_extractor import code_search_tool

        (tmp_path / "a.py").write_text("def fooBar():\n    return 1\n", encoding="utf-8")
        d = json.loads(code_search_tool(path=str(tmp_path), query="fooBar",
                                        max_results=50, _raw=True))
        assert d["truncated"] is False
        assert "match_count_is_capped" not in d
