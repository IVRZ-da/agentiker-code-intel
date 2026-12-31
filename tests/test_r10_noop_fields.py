"""R10-11/12/13/21: wirkungslose Felder werden wirksam oder verschwinden.

* ``safe_delete.language`` filterte die Referenzsuche nicht (JS-Referenz blockte
  das Loeschen eines Python-Symbols).
* ``explain.character`` wurde angenommen und nie gelesen.
* ``code_graph: format`` wurde bei 11 von 12 Ops als Ausgabemodus geschluckt —
  ``format='tree'`` wurde still zu JSON.
* ``refactor.language`` wirkte im Verzeichnis-Modus nicht.
"""

from __future__ import annotations

import json

import pytest

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path


@pytest.fixture(scope="module", autouse=True)
def _dispatcher_surface():
    """t2 (0.6.176): Default ist die Einzel-Tool-Flaeche; diese Tests pruefen die
    Dispatcher-Flaeche -> Namespace-Modus an, Katalog-Cache davor/danach leer."""
    import os as _os

    import code_intel.namespaces as _ns

    _prev = _os.environ.get("CODE_INTEL_NAMESPACES")
    _os.environ["CODE_INTEL_NAMESPACES"] = "1"
    _ns.reset_catalog()
    yield
    _ns.reset_catalog()
    if _prev is None:
        _os.environ.pop("CODE_INTEL_NAMESPACES", None)
    else:
        _os.environ["CODE_INTEL_NAMESPACES"] = _prev



@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


class TestSafeDeleteLanguage:
    def test_reference_search_filters_by_language(self, tmp_path):
        from code_intel.tools.ast_edit_tools.base import _ast_search_references

        (tmp_path / "defs.py").write_text("def foo():\n    return 1\n")
        (tmp_path / "caller.py").write_text("x = foo()\n")
        (tmp_path / "caller.js").write_text("const x = foo();\n")

        refs = _ast_search_references(str(tmp_path), "foo", language="python")

        files = {r["file"] for r in refs}
        assert any(f.endswith(".py") for f in files)
        assert not any(f.endswith(".js") for f in files), files

    def test_without_language_all_extensions_are_searched(self, tmp_path):
        from code_intel.tools.ast_edit_tools.base import _ast_search_references

        (tmp_path / "caller.py").write_text("x = foo()\n")
        (tmp_path / "caller.js").write_text("const x = foo();\n")

        refs = _ast_search_references(str(tmp_path), "foo")

        files = {r["file"] for r in refs}
        assert any(f.endswith(".py") for f in files)
        assert any(f.endswith(".js") for f in files)


class TestExplainCharacter:
    def test_character_is_gone_from_schema(self, specs_fixture=None):
        from code_intel.tools.explain_extractor import CODE_EXPLAIN_SCHEMA

        props = CODE_EXPLAIN_SCHEMA["parameters"]["properties"]
        assert "character" not in props
        assert "line" in props

    def test_character_is_reported_as_ignored(self, dispatch, tmp_path):
        path = tmp_path / "a.py"
        path.write_text("def alpha(x):\n    return x + 1\n")
        out = json.loads(dispatch["code_search"]({
            "op": "explain", "path": str(path), "line": 1,
            "character": 14, "format": "json",
        }))
        assert out.get("ignored_fields") == ["character"]


class TestGraphFormat:
    def test_unknown_format_value_is_reported(self, dispatch, tmp_path):
        # R52-22: unbekanntes format ist jetzt ein Fehler (vorher R10-13
        # ignored_fields), konsistent mit der Legacy-Fassade.
        (tmp_path / "a.py").write_text("def f():\n    return 1\n")
        out = json.loads(dispatch["code_graph"]({
            "op": "hot_paths", "path": str(tmp_path), "format": "xml",
        }))
        assert out.get("status") == "error", out
        assert "xml" in out.get("error", "")

    def test_known_format_value_is_the_output_mode(self, dispatch, tmp_path):
        (tmp_path / "a.py").write_text("def f():\n    return 1\n")
        out = json.loads(dispatch["code_graph"]({
            "op": "hot_paths", "path": str(tmp_path), "format": "json",
        }))
        assert out["status"] == "ok"
        assert "ignored_fields" not in out


class TestRefactorLanguage:
    def test_language_filters_directory_scan(self, dispatch, tmp_path):
        (tmp_path / "a.py").write_text("def f():\n    return 1\n")
        (tmp_path / "b.ts").write_text("function f(): number { return 1; }\n")

        out = json.loads(dispatch["code_edit"]({
            "op": "refactor", "path": str(tmp_path),
            "pattern": "return 1", "rewrite": "return 2",
            "language": "python", "dry_run": True,
        }))

        assert out["status"] == "ok", out
        assert out["match_count"] == 1, out
