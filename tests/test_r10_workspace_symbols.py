"""R10-3: ``workspace_symbols`` bewirbt ``max_results``, nicht ``limit``.

Der Handler las immer ``max_results`` (Default 50); das Schema und ``op=help``
nannten ``limit``. Folge: ``limit=2`` war wirkungslos und ohne Warnung, und das
funktionierende ``max_results`` wurde als „does not read" verwarnt.
"""

from __future__ import annotations

import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)


@pytest.fixture(scope="module")
def specs():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec for spec in ns.build_tool_specs(catalog)}


class TestSchema:
    def test_schema_declares_max_results(self, specs):
        props = specs["code_meta"]["schema"]["parameters"]["properties"]
        assert "max_results" in props
        assert "limit" not in props, "limit ohne Handler"

    def test_help_lists_max_results(self):
        from code_intel.tools import op_meta

        help_text = op_meta.help_text("workspace_symbols")
        assert "max_results" in help_text
        assert "limit," not in help_text, help_text


class TestHandler:
    def test_handler_forwards_max_results(self, monkeypatch):
        from code_intel.lsp import tools_handler as th

        seen = {}

        def fake_tool(**kwargs):
            seen.update(kwargs)
            return '{"status": "ok"}'

        monkeypatch.setattr(th, "code_workspace_symbols_tool", fake_tool)
        th._handle_code_workspace_symbols({"query": "x", "max_results": 7})

        assert seen["max_results"] == 7

    def test_dispatch_passes_max_results_through(self, specs):
        handler = specs["code_meta"]["handler"]
        out = json.loads(handler({
            "op": "workspace_symbols", "query": "parse", "path": "/tmp",
            "max_results": 2, "format": "json",
        }))
        assert "ignored_fields" not in out
