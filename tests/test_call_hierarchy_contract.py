"""Vertragstests fuer den Namespace-Dispatcher (Bughunt Runde 9, R9-03/R9C-12).

Zwei Zusagen, die vorher gebrochen waren:

* ``code_graph.direction`` wurde aus allen Ops zu einem Enum gemergt
  (``LR|TD``), obwohl ``op=call_hierarchy`` ``incoming|outgoing|both`` braucht.
  Ein schema-konformer Aufruf lieferte eine **leere Antwort ohne Fehler**.
* Der Deckel-Hinweis nannte fest ``path=, depth=, limit=`` — bei
  ``code_search`` gibt es kein ``limit`` (R9C-12).
"""

from __future__ import annotations

import json

import pytest


@pytest.fixture
def specs():
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    ns.reset_catalog()
    catalog = ns.build_catalog(
        __import__("code_intel")._register_ast_tools, register_lsp_tools
    )
    return {spec["name"]: spec for spec in ns.build_tool_specs(catalog)}


def _direction_enum(spec) -> list[str]:
    props = spec["schema"]["parameters"]["properties"]
    return list(props["direction"].get("enum") or [])


class TestDirectionEnum:
    def test_enum_contains_both_meanings(self, specs):
        enum = _direction_enum(specs["code_graph"])
        assert "LR" in enum and "TD" in enum
        # call_hierarchy ist seit Ops-Diaet 0.6.162 advanced; sein eigenes
        # Enum (incoming/outgoing/both) validiert der Op-Handler selbst.
        out = specs["code_graph"]["handler"](
            {"op": "call_hierarchy", "path": __file__, "line": 1, "direction": "bogus"}
        )
        data = json.loads(out)
        assert data["status"] == "error"
        for value in ("incoming", "outgoing", "both"):
            assert value in data["error"], data["error"]

    def test_mermaid_value_is_rejected_with_a_message(self, specs):
        handler = specs["code_graph"]["handler"]
        out = handler(
            {"op": "call_hierarchy", "path": __file__, "line": 1, "direction": "LR"}
        )
        assert out.strip(), "leere Antwort statt Fehler"
        data = json.loads(out)
        assert data["status"] == "error"
        assert "direction" in data["error"]
        assert "incoming" in data["error"]

    def test_valid_direction_is_accepted(self, specs):
        handler = specs["code_graph"]["handler"]
        out = handler(
            {"op": "call_hierarchy", "path": __file__, "line": 1, "direction": "both"}
        )
        assert out.strip()


class TestCapHint:
    def test_hint_names_fields_that_exist(self, specs):
        """Ein Hinweis auf ein nicht existierendes Feld kostet einen Fehlversuch."""
        from code_intel._limits import cap_output

        spec = specs["code_search"]
        params = spec["schema"]["parameters"]["properties"]
        big = json.dumps({"status": "ok", "results": [{"i": i, "pad": "x" * 300}
                                                      for i in range(200)]})
        assert len(big.encode()) > 8 * 1024

        capped = cap_output(
            big,
            limit=8 * 1024,
            hint=f"code_search op=search: narrow with "
                 f"{__import__('code_intel.namespaces', fromlist=['_narrow_fields'])._narrow_fields(spec)}",
        )
        data = json.loads(capped)
        hint = data["truncated"]["hint"]
        named = [token for token in ("depth=", "limit=", "max_results=", "path=") if token in hint]
        assert named, hint
        for token in named:
            field = token.rstrip("=")
            assert field in params, f"Hinweis nennt '{field}', das es nicht gibt"
