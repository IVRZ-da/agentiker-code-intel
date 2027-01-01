"""R57-09/10: batch-Envelope-Budget <= MAX_OUTPUT_BYTES; format-Enum nur bei Einstimmigkeit.

R57-09: ``code_search op=batch`` mit 12 Sub-Ops ergab 9198 B (> 8192) weil der
Floor 800 je Eintrag den Envelope-Overhead nicht einrechnete.
R57-10: Das bughunt-Gruppenschema versprach ``format=markdown`` fuer alle 14 Ops,
obwohl nur report/export ein format-Enum deklarieren.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

REPO = str(Path(__file__).resolve().parent.parent)


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(
        code_intel._register_ast_tools, register_lsp_tools, code_intel._register_bughunt,
    )
    return {spec["name"]: spec for spec in ns.build_tool_specs(catalog)}


def test_bughunt_gruppenschema_ohne_format_enum(dispatch):
    schema = dispatch["bughunt"]["schema"]
    fmt = schema["parameters"]["properties"].get("format") or {}
    assert "enum" not in fmt, fmt
    assert "op=help" in fmt.get("description", ""), fmt


def test_batch_envelope_bleibt_im_budget(dispatch):
    from code_intel._limits import MAX_OUTPUT_BYTES

    out = dispatch["code_search"]["handler"]({
        "op": "batch",
        "ops": [{"op": "search", "path": REPO, "query": "def ", "pattern": "def"}] * 12,
    })
    assert len(out.encode("utf-8")) <= MAX_OUTPUT_BYTES, len(out.encode("utf-8"))
    data = json.loads(out)
    assert len(data["batch"]) == 11, len(data["batch"])
    assert data["status"] in ("ok", "partial", "truncated"), data.get("status")
