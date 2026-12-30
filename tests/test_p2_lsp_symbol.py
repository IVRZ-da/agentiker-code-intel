"""P1/t7: code_lsp definition/references akzeptieren symbol= statt line=."""

from __future__ import annotations

import json

import pytest

from code_intel.lsp.tools_handler import _symbol_resolved_args


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


def _py(tmp_path):
    p = tmp_path / "m.py"
    p.write_text(
        "def alpha():\n    return 1\n\n\ndef beta():\n    return alpha()\n",
        encoding="utf-8",
    )
    return p


def test_resolves_symbol_to_line(tmp_path):
    p = _py(tmp_path)
    args, err = _symbol_resolved_args(
        {"path": str(p), "symbol": "beta"}, "references"
    )
    assert err is None
    assert args["line"] == 5
    assert "character" in args


def test_unknown_symbol_is_error(tmp_path):
    p = _py(tmp_path)
    _args, err = _symbol_resolved_args({"path": str(p), "symbol": "nix_da"}, "references")
    assert err is not None
    assert "not found" in err


def test_line_wins_over_symbol(tmp_path):
    p = _py(tmp_path)
    args = {"path": str(p), "symbol": "beta", "line": 2}
    out, err = _symbol_resolved_args(args, "definition")
    assert err is None
    assert out["line"] == 2


def test_dispatch_references_with_symbol(dispatch):
    from code_intel import _write_guard

    out = dispatch["code_lsp"]({
        "op": "references", "path": _write_guard.__file__, "symbol": "guard_write",
    })
    data = json.loads(out) if out.lstrip().startswith("{") else None
    if data is not None:
        assert data.get("status") in ("ok", "partial"), data
        assert data.get("query", {}).get("line", 0) >= 1, data
        assert data.get("method") == "lsp", data
    else:
        assert "guard_write" in out or "references" in out.lower()
        assert "❌" not in out
