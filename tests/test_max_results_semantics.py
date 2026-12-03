"""Parameter-Semantik: ``max_results``/``limit`` verhalten sich ueberall gleich.

Befunde R8-17, R8-19, R9C-12:

* ``max_results=0`` bedeutete in ``op=search`` »sofort 0 Treffer«, in
  ``op=symbols`` »unbegrenzt« — derselbe dokumentierte Wert, zwei Ergebnisse.
* ``code_meta op=workspace_symbols`` **deklarierte** ``limit`` im Schema, der
  Handler las aber nur ``max_results``; ``limit=1`` lieferte alle Treffer.
"""

from __future__ import annotations

import inspect
import json
import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)


def _payload(out: str) -> dict:
    data = json.loads(out)
    assert isinstance(data, dict)
    return data


class TestSearchZeroMeansUnlimited:
    def test_zero_returns_matches(self, tmp_path):
        from code_intel.tools.search_extractor import code_search_tool

        (tmp_path / "a.py").write_text("alpha = 1\nbeta = 2\n", "utf-8")
        data = _payload(
            code_search_tool(str(tmp_path), query="(identifier) @id", max_results=0)
        )
        assert data["status"] == "ok"
        assert data["match_count"] >= 2

    def test_positive_limit_still_caps(self, tmp_path):
        from code_intel.tools.search_extractor import code_search_tool

        (tmp_path / "a.py").write_text("alpha = 1\nbeta = 2\n", "utf-8")
        data = _payload(
            code_search_tool(str(tmp_path), query="(identifier) @id", max_results=1)
        )
        assert data["match_count"] == 1
        assert data["truncated"] is True


class TestWorkspaceSymbolsLimit:
    def test_limit_is_a_real_parameter(self):
        """R8-19: das Schema nannte `limit`, die Signatur kannte es nicht."""
        from code_intel.lsp.tools_handler import code_workspace_symbols_tool

        params = inspect.signature(code_workspace_symbols_tool).parameters
        assert "limit" in params
        assert "max_results" in params

    def test_missing_path_names_the_path(self):
        """Die Meldung war »No type definition found at position« — falsch."""
        from code_intel.lsp.tools_handler import code_workspace_symbols_tool

        data = _payload(code_workspace_symbols_tool("x", path="/gibt/es/nicht/r9"))
        assert data["status"] == "error"
        assert "Path not found" in data["error"]

    def test_ast_fallback_respects_the_limit(self, tmp_path):
        from code_intel.lsp.tools_handler import _wss_ast_fallback

        (tmp_path / "a.py").write_text(
            "def alpha():\n    return 1\n\ndef alpha_two():\n    return 2\n", "utf-8"
        )
        found = _wss_ast_fallback("alpha", tmp_path, None, 1, "python")
        assert len(found["symbols"]) <= 1
