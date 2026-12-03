"""R10-2: ``ignored_fields`` misst die gelesene Menge, nicht das Op-Schema.

Vorher galt: ``ignored = [k for k in payload if k not in props]``, wobei
``props`` die Properties des **eigenen** ``code_<op>``-Schemas waren. Ein Feld,
das die Op deklariert und dann nicht liest, konnte so nie gemeldet werden —
und ein Feld, das der Handler liest, aber im Schema fehlt, wurde faelschlich als
„does not read" verwarnt (``workspace_symbols.max_results``).

Grenze dieser Loesung (bewusst): gemeldet wird, was der Handler **gar nicht
liest**. Ein Feld, das gelesen und im Handler verworfen wird, bleibt stumm —
das sind eigene Befunde (R10-10, R10-12, R10-13).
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


@pytest.fixture()
def project(tmp_path):
    (tmp_path / "a.py").write_text(
        "def alpha(x):\n    return x + 1\n\n\ndef beta(y):\n    return alpha(y)\n"
    )
    return tmp_path


class TestDeclaredButUnread:
    def test_field_of_another_op_in_the_same_schema_is_reported(self, dispatch, project):
        """``direction`` gehoert zu ``diagram_symbol``; ``metrics`` liest es nie."""
        out = json.loads(dispatch["code_graph"]({
            "op": "metrics", "path": str(project), "direction": "LR",
        }))
        assert out["status"] == "ok"
        assert out.get("ignored_fields") == ["direction"]

    def test_unknown_field_is_still_reported(self, dispatch, project):
        out = json.loads(dispatch["code_review"]({
            "op": "unused_finder", "path": str(project), "bogus": 1,
        }))
        assert out.get("ignored_fields") == ["bogus"]


class TestReadButNotInSchema:
    def test_workspace_symbols_max_results_is_not_flagged(self, dispatch, project):
        """Der Handler liest ``max_results`` — die Warnung war falsch (B2)."""
        out = json.loads(dispatch["code_meta"]({
            "op": "workspace_symbols", "query": "alpha", "path": str(project),
            "max_results": 1,
        }))
        assert "ignored_fields" not in out, out.get("ignored_fields")

    def test_workspace_symbols_limit_is_flagged(self, dispatch, project):
        """``limit`` steht im Schema, wird aber von keinem Handler gelesen."""
        out = json.loads(dispatch["code_meta"]({
            "op": "workspace_symbols", "query": "alpha", "path": str(project),
            "limit": 1,
        }))
        assert out.get("ignored_fields") == ["limit"]


class TestNoFalsePositives:
    def test_required_fields_are_never_flagged(self, dispatch, project):
        """Pflichtfelder muessen als gelesen gelten, sonst warnt jede Antwort."""
        out = json.loads(dispatch["code_search"]({
            "op": "symbols", "path": str(project / "a.py"), "format": "json",
        }))
        assert "ignored_fields" not in out

    def test_used_optional_field_is_not_flagged(self, dispatch, project):
        out = json.loads(dispatch["code_search"]({
            "op": "symbols", "path": str(project / "a.py"), "max_results": 5,
        }))
        assert "ignored_fields" not in out
