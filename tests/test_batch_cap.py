"""``op=batch`` laeuft durch denselben Deckel wie jeder Einzelaufruf (R9A-02).

Der Batch-Zweig baute sein JSON am Dispatcher vorbei und gab 49 KB zurueck,
obwohl das Budget 8 KB ist — mit acht Ops war ein Aufruf teurer als acht
Einzelaufrufe.
"""

from __future__ import annotations

import json

import pytest

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path

MAX_BYTES = 8192


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


def test_batch_respects_the_output_cap(dispatch):
    plugin = "/home/jo/.hermes/plugins/code_intel"
    subs = [{"op": "symbols", "path": f"{plugin}/tools", "max_results": 500}] * 8
    out = dispatch["code_search"]({"op": "batch", "ops": subs})
    assert len(out.encode("utf-8")) <= MAX_BYTES, "batch ignoriert den Deckel"
    data = json.loads(out)
    assert data["status"] in {"ok", "partial"}
    assert "batch" in data
