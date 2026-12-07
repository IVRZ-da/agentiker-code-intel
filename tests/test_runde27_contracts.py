"""Runde 27: Vertraege fuer Kind-Map, overview-depth und Sprachliste.

R26-19 (Map doppelt), R26-20 (depth — als Vertrag festgenagelt), R26-21 (Sprachliste).
"""

from __future__ import annotations

from pathlib import Path

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path


class TestKindMapSingleSource:
    """R26-19: Die Map lag doppelt vor; nur tools/language.py wirkt live."""

    def test_beide_module_teilen_dasselbe_objekt(self):
        from code_intel import _kind_map
        from code_intel.code_tools import _NODE_KIND_MAP as in_tools_root
        from code_intel.tools.language import _NODE_KIND_MAP as in_language

        assert in_tools_root is _kind_map.NODE_KIND_MAP
        assert in_language is _kind_map.NODE_KIND_MAP

    def test_map_ist_nicht_leer_und_typisiert(self):
        from code_intel._kind_map import NODE_KIND_MAP

        assert len(NODE_KIND_MAP) >= 40, len(NODE_KIND_MAP)
        assert NODE_KIND_MAP["static_item"] == "variable"


class TestOverviewDepth:
    """R26-20: depth wirkt nur dort, wo es Kindknoten gibt (Klassen).

    An einem klassenlosen Modul sind depth=0/1/2 identisch — das ist korrekt und
    war die Ursache des Fehlbefunds. Der Vertrag wird hier festgenagelt.
    """

    def test_depth_null_zeigt_keine_methoden(self, tmp_path: Path):
        from code_intel.tools.overview import code_overview_tool

        f = tmp_path / "k.py"
        f.write_text(
            "class A:\n    def m1(self): pass\n    def m2(self): pass\n\ndef frei(): pass\n",
            encoding="utf-8",
        )
        out = code_overview_tool(str(f), depth=0)
        assert "class A" in out
        assert "method m1" not in out
        assert "function frei" in out

    def test_depth_eins_zeigt_methoden(self, tmp_path: Path):
        from code_intel.tools.overview import code_overview_tool

        f = tmp_path / "k.py"
        f.write_text(
            "class A:\n    def m1(self): pass\n    def m2(self): pass\n\ndef frei(): pass\n",
            encoding="utf-8",
        )
        out = code_overview_tool(str(f), depth=1)
        assert "method m1" in out and "method m2" in out

    def test_klassenlose_datei_ist_flach(self, tmp_path: Path):
        from code_intel.tools.overview import code_overview_tool

        f = tmp_path / "f.py"
        f.write_text("def a(): pass\ndef b(): pass\n", encoding="utf-8")
        assert code_overview_tool(str(f), depth=0) == code_overview_tool(str(f), depth=2)


class TestLanguageList:
    """R26-21: Die Fehlermeldung nannte c/cpp, fuer die es keine Query gibt."""

    def test_liste_ist_die_der_queries(self, tmp_path: Path):
        from code_intel.tools.symbol_queries import _SYMBOL_QUERIES
        from code_intel.tools.symbols import code_symbols_tool

        f = tmp_path / "x.py"
        f.write_text("def a(): pass\n", encoding="utf-8")
        out = code_symbols_tool(str(f), language="py", _raw=True)
        assert "Unknown language" in out, out[:200]
        for name in _SYMBOL_QUERIES:
            assert name in out, f"{name} fehlt in der Meldung"
        assert "cpp" not in out, "cpp hat keine Symbol-Query"
