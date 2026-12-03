"""Wirkungslose Parameter werden gemeldet (R8-40).

Das Schema einer Gruppe vereinigt die Felder aller Ops: ``depth`` kennt nur
``overview``, ``character`` nur die Positions-Ops. Bei einer anderen Op wurde
das Feld still verschluckt — der Agent glaubte, es habe gewirkt.
"""

from __future__ import annotations

import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

PLUGIN = "/home/jo/.hermes/plugins/code_intel"


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


def test_unused_field_is_reported(dispatch):
    out = dispatch["code_search"](
        {"op": "symbols", "path": f"{PLUGIN}/_fmt.py", "depth": 3}
    )
    data = json.loads(out)
    # status kann "partial" sein, wenn die Antwort gekuerzt wurde (R10-15)
    assert data["status"] in ("ok", "partial")
    assert data.get("ignored_fields") == ["depth"]
    assert "does not read" in data.get("hint", "")


def test_used_field_is_not_reported(dispatch):
    out = dispatch["code_search"](
        {"op": "symbols", "path": f"{PLUGIN}/_fmt.py", "max_results": 5}
    )
    assert "ignored_fields" not in json.loads(out)


def test_unknown_op_field_is_reported(dispatch):
    out = dispatch["code_meta"](
        {"op": "export", "path": PLUGIN, "totally_made_up": 1}
    )
    data = json.loads(out)
    assert data.get("ignored_fields") == ["totally_made_up"]
