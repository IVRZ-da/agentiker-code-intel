"""R10-C7: ``line`` ist optional, wenn ``symbol`` eindeutig ist.

``rename``, ``call_hierarchy`` und ``diagram_symbol`` verlangten ``line``,
obwohl das im Schema beworbene ``symbol`` genuegt — der Aufruf scheiterte mit
"requires line" und der Agent brauchte einen zweiten Versuch. Jetzt wird die
Position per Symbolname aufgeloest; bei Mehrdeutigkeit kommt eine
Kandidatenliste statt eines blinden Treffers.
"""

from __future__ import annotations

import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


class TestResolveSymbolPosition:
    def test_single_match_returns_its_line(self, tmp_path):
        from code_intel.tools.symbols_extractor import resolve_symbol_position

        path = tmp_path / "a.py"
        path.write_text("def first():\n    pass\n\n\ndef second():\n    pass\n")

        line, char, err = resolve_symbol_position(str(path), "second")

        assert err is None, err
        assert line == 5, line
        assert char is None

    def test_unknown_symbol_names_the_problem(self, tmp_path):
        from code_intel.tools.symbols_extractor import resolve_symbol_position

        path = tmp_path / "a.py"
        path.write_text("def first():\n    pass\n")

        line, char, err = resolve_symbol_position(str(path), "nope")

        assert line is None and char is None
        assert "not found" in err
        assert "line=" in err, "der Hinweis muss den Ausweg nennen"

    def test_ambiguous_symbol_lists_the_candidates(self, tmp_path):
        from code_intel.tools.symbols_extractor import resolve_symbol_position

        path = tmp_path / "a.py"
        path.write_text(
            "class A:\n    def dup(self):\n        pass\n\n\n"
            "class B:\n    def dup(self):\n        pass\n"
        )

        line, char, err = resolve_symbol_position(str(path), "dup")

        assert line is None
        assert "ambiguous" in err
        assert "line 2" in err and "line 7" in err, err

    def test_directory_is_resolved_instead_of_rejected(self, tmp_path):
        """R12-02: Ein Projektverzeichnis ist der normale ``path`` der Graph-Ops.

        Vorher endete jeder symbolbasierte Aufruf hier mit "Not a file" — der
        beworbene Aufruf war damit unmoeglich. Jetzt wird der Baum durchsucht;
        ein unbekanntes Symbol meldet "not found under".
        """
        from code_intel.tools.symbols_extractor import resolve_symbol_position

        line, _char, err = resolve_symbol_position(str(tmp_path), "x")
        assert line is None
        assert "not found under" in err

    def test_directory_finds_the_symbol(self, tmp_path):
        from code_intel.tools.symbols_extractor import resolve_symbol_position

        (tmp_path / "mod.py").write_text("def tree_marker():\n    return 1\n")
        line, _char, err = resolve_symbol_position(str(tmp_path), "tree_marker")
        assert err is None, err
        assert line == 1


class TestOpsAcceptSymbolOnly:
    def test_rename_without_line(self, dispatch, tmp_path):
        path = tmp_path / "a.py"
        path.write_text("def alpha():\n    return 1\n")

        out = json.loads(dispatch["code_edit"]({
            "op": "rename", "path": str(path), "symbol": "alpha",
            "new_name": "beta", "dry_run": True,
        }))

        # kein "requires line" mehr; ohne LSP kommt der Bridge-Hinweis
        assert "requires line" not in json.dumps(out), out

    def test_rename_unknown_symbol_is_an_error(self, dispatch, tmp_path):
        path = tmp_path / "a.py"
        path.write_text("def alpha():\n    return 1\n")

        out = json.loads(dispatch["code_edit"]({
            "op": "rename", "path": str(path), "symbol": "zzz",
            "new_name": "beta", "dry_run": True,
        }))

        assert out["status"] == "error", out
        assert "not found" in out["error"]

    def test_rename_still_requires_new_name(self, dispatch, tmp_path):
        path = tmp_path / "a.py"
        path.write_text("def alpha():\n    return 1\n")

        out = json.loads(dispatch["code_edit"]({
            "op": "rename", "path": str(path), "symbol": "alpha",
        }))

        assert out["status"] == "error"
        assert "new_name" in out["error"]

    def test_call_hierarchy_without_line(self, dispatch, tmp_path, monkeypatch):
        from code_intel.lsp import call_hierarchy as ch

        path = tmp_path / "a.py"
        path.write_text("def alpha():\n    return 1\n")

        class FakeBridge:
            def ensure_initialized(self):
                return True

            def incoming_calls(self, *a, **kw):
                return []

            def outgoing_calls(self, *a, **kw):
                return []

        class FakeManager:
            def get_bridge(self, lang, target):
                return FakeBridge()

        monkeypatch.setattr(ch, "get_lsp_manager", lambda: FakeManager())

        out = json.loads(dispatch["code_graph"]({
            "op": "call_hierarchy", "path": str(path), "symbol": "alpha",
            "format": "json",
        }))

        assert out["status"] in ("ok", "partial"), out
        assert out["line"] == 1, out

    def test_diagram_symbol_requires_line_or_symbol(self, dispatch, tmp_path):
        path = tmp_path / "a.py"
        path.write_text("def alpha():\n    return 1\n")

        out = json.loads(dispatch["code_graph"]({
            "op": "diagram_symbol", "path": str(path), "format": "json",
        }))

        assert out["status"] == "error"
        assert "line= (position) or symbol=" in out["error"], out["error"]
