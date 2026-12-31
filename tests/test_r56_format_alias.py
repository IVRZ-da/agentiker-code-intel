"""R56-21/R56-23: format-Alias bei format-eigenen Ops + Gruppen-Enum.

``code_graph op=dependency_graph format=text`` lehnte der Dispatcher mit
„does not accept format='text' (valid: json, tree, mermaid)" ab, obwohl
``text`` ein Ausgabemodus-Alias ist; ``format=panel`` ging. Ausserdem vereinigte
``_param_meta`` die Op-Enums von ``format`` und versprach ``call_hierarchy``
den Wert ``mermaid``, den nur ``dependency_graph`` kennt. Legacy lehnte den
Alias ebenfalls ab (dependency_graph) bzw. ignorierte ihn still.
"""

from __future__ import annotations

import json

import pytest

from code_intel import namespaces as ns


@pytest.fixture()
def dispatcher(monkeypatch):
    monkeypatch.setenv("CODE_INTEL_NAMESPACES", "1")
    import code_intel
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(lambda t: code_intel._register_ast_tools(t), register_lsp_tools)
    specs = {s["name"]: s for s in ns.build_tool_specs(catalog)}
    return specs


@pytest.fixture()
def project(tmp_path):
    (tmp_path / "mod.py").write_text(
        "def alpha(a):\n    return beta(a)\n\n\ndef beta(x):\n    return x\n",
        encoding="utf-8",
    )
    return tmp_path


@pytest.fixture()
def source(project):
    return str(project / "mod.py")


# ── Namespace: format-Alias wird Ausgabemodus ──────────────────────────────


@pytest.mark.parametrize("alias", ["text", "panel", "human", "pretty", "rich"])
def test_dependency_graph_accepts_output_mode_alias(dispatcher, project, alias):
    out = dispatcher["code_graph"]["handler"](
        {"op": "dependency_graph", "path": str(project), "format": alias}
    )
    assert "does not accept" not in out, out[:200]
    assert "unsupported format" not in out, out[:200]


def test_call_hierarchy_accepts_text_alias(dispatcher, source):
    out = dispatcher["code_graph"]["handler"](
        {"op": "call_hierarchy", "path": source, "symbol": "alpha", "format": "text"}
    )
    assert "does not accept" not in out, out[:200]


def test_dependency_graph_json_stays_op_format(dispatcher, project):
    out = dispatcher["code_graph"]["handler"](
        {"op": "dependency_graph", "path": str(project), "format": "json"}
    )
    data = json.loads(out)
    assert data.get("status") == "ok", data


def test_call_hierarchy_mermaid_rejected_with_own_enum(dispatcher, source):
    out = dispatcher["code_graph"]["handler"](
        {"op": "call_hierarchy", "path": source, "symbol": "alpha", "format": "mermaid"}
    )
    data = json.loads(out)
    assert data.get("status") == "error", data
    assert "json, tree" in data["error"], data


def test_dependency_graph_svg_still_rejected(dispatcher, project):
    out = dispatcher["code_graph"]["handler"](
        {"op": "dependency_graph", "path": str(project), "format": "svg"}
    )
    data = json.loads(out)
    assert data.get("status") == "error", data
    assert "mermaid" in data["error"], data


# ── R56-23: Gruppen-Schema verspricht kein fremdes Op-Enum ─────────────────


def test_group_schema_drops_conflicting_format_enum(dispatcher):
    prop = dispatcher["code_graph"]["schema"]["parameters"]["properties"]["format"]
    assert "enum" not in prop, prop
    assert "op-eigenes format" in prop.get("description", "")


def test_single_op_group_keeps_its_format_enum():
    seen: dict = {}

    def _handler(args):
        seen.update(args)
        return "graph LR"

    catalog = {
        "code_dependency_graph": {
            "schema": {
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "root"},
                        "format": {
                            "type": "string",
                            "enum": ["mermaid", "tree"],
                            "description": "Output format: 'mermaid' (default) or 'tree'",
                        },
                    },
                    "required": ["path"],
                }
            },
            "handler": _handler,
            "description": "dep graph",
        }
    }
    spec = next(s for s in ns.build_tool_specs(catalog) if s["name"] == "code_graph")
    prop = spec["schema"]["parameters"]["properties"]["format"]
    assert prop["enum"] == ["mermaid", "tree"]


# ── Legacy-Flaeche: gleiches Verhalten ─────────────────────────────────────


@pytest.fixture()
def legacy_tools(monkeypatch):
    monkeypatch.delenv("CODE_INTEL_NAMESPACES", raising=False)
    import code_intel

    rec = ns._Catalog()
    code_intel._register_lsp_and_cache(rec)
    return rec.tools


def test_legacy_dependency_graph_accepts_text_alias(legacy_tools, project):
    out = legacy_tools["code_dependency_graph"]["handler"](
        {"path": str(project), "format": "text"}
    )
    assert "does not accept" not in out, out[:200]
    assert "unsupported format" not in out, out[:200]


def test_legacy_dependency_graph_keeps_own_enum(legacy_tools, project):
    out = legacy_tools["code_dependency_graph"]["handler"](
        {"path": str(project), "format": "mermaid"}
    )
    assert "does not accept" not in out, out[:200]


def test_legacy_tool_without_format_applies_alias(legacy_tools, source):
    out = legacy_tools["code_symbols"]["handler"](
        {"path": source, "format": "json", "max_results": 5}
    )
    data = json.loads(out)
    assert data.get("status") == "ok", data
    assert data.get("symbols"), data
