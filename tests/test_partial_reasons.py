"""Tests fuer t9: reason_code/Semantik, Query-Fehler mit Beispiel, Pflichtfeld-Meldung."""

from __future__ import annotations

import json

import pytest

from code_intel._limits import cap_output, infer_reason_code
from code_intel.namespaces import _ensure_status
from code_intel.tools.search_extractor import _resolve_query, _ts_query_example
from code_intel.tools.search_extractor import code_search_tool as _search_impl


def _j(text: str) -> dict:
    return json.loads(text)


def test_infer_reason_code_priority_and_signals():
    assert infer_reason_code("no-dict") is None
    assert infer_reason_code({"status": "ok", "items": []}) is None
    assert infer_reason_code({"reason_code": "custom", "truncated": True}) == "custom"
    assert infer_reason_code({"truncated": {"dropped": 1}, "warning": "x"}) == "truncated"
    assert infer_reason_code({"scan_truncated": True}) == "truncated"
    assert infer_reason_code({"call_graph_truncated": True}) == "truncated"
    assert infer_reason_code({"tree_sitter_error": "boom"}) == "heuristic"
    assert infer_reason_code({"reference_type": "ast_fallback"}) == "heuristic"
    assert infer_reason_code({"mode": "text-filter"}) == "heuristic"
    assert infer_reason_code({"partial": True}) == "degraded"
    assert infer_reason_code({"failed_count": 2}) == "degraded"
    assert infer_reason_code({"errors": [{"path": "x", "error": "y"}]}) == "degraded"


def test_cap_output_sets_truncated_reason_code():
    payload = {"status": "ok", "items": [{"id": i, "text": "x" * 80} for i in range(300)]}
    data = _j(cap_output(json.dumps(payload), limit=2000, hint="narrow"))
    assert data["truncated"]
    assert data["reason_code"] == "truncated"

    # Stufe-3-Stub (reine Skalar-Dicts): reason_code bleibt erhalten.
    scalars = {"status": "ok", "blob": "y" * 5000, "other": "z" * 5000}
    stub = _j(cap_output(json.dumps(scalars), limit=400, hint="narrow"))
    assert stub.get("truncated") is True
    assert stub.get("reason_code") == "truncated"


def test_ensure_status_reason_codes():
    data = _j(_ensure_status('{"truncated": true, "items": []}'))
    assert data["status"] == "partial"
    assert data["reason_code"] == "truncated"

    data = _j(_ensure_status('{"truncated": true, "reference_type": "ast_fallback"}'))
    assert data["status"] == "partial"
    assert data["reason_code"] == "truncated"  # truncation schlaegt heuristic

    data = _j(_ensure_status('{"status": "ok", "truncated": true}'))
    assert data["status"] == "partial"
    assert data["reason_code"] == "truncated"

    data = _j(_ensure_status(json.dumps({
        "status": "partial",
        "errors": [{"path": "a.py", "error": "boom"}],
        "failed_count": 1,
    })))
    assert data["status"] == "partial"
    assert data["reason_code"] == "degraded"

    data = _j(_ensure_status('{"reference_type": "ast_fallback", "status": "partial"}'))
    assert data["reason_code"] == "heuristic"

    data = _j(_ensure_status(json.dumps({
        "status": "error", "error": "Invalid tree-sitter query: bad",
    })))
    assert data["status"] == "error"
    assert data["reason_code"] == "query_error"

    data = _j(_ensure_status('{"scan_truncated": true, "files_scanned": 1}'))
    assert data["status"] == "partial"
    assert data["reason_code"] == "truncated"

    # Unveraendertes ok-Payload bekommt keinen reason_code.
    ok = '{"status": "ok", "total": 3}'
    assert _ensure_status(ok) == ok


@pytest.fixture
def catalog():
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    ns.reset_catalog()
    return ns.build_catalog(
        __import__("code_intel")._register_ast_tools, register_lsp_tools
    )


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "mod.py").write_text("def foo():\n    return 1\n")
    return root


def _handler(catalog, group: str):
    specs = {s["name"]: s for s in __import__("code_intel").namespaces.build_tool_specs(catalog)}
    return specs[group]["handler"]


def test_missing_field_message_is_precise(catalog, project):
    handler = _handler(catalog, "code_search")
    data = _j(handler({"op": "search"}))
    assert data["status"] == "error"
    assert data["reason_code"] == "missing_field"
    err = data["error"]
    assert "requires path" in err
    assert "path (fehlt;" in err
    assert "Absolute file or directory path" in err
    assert "(got: nothing)" in err
    assert "Fertig:" in err

    data = _j(handler({"op": "search", "path": ""}))
    assert data["reason_code"] == "missing_field"
    assert "path (leer;" in data["error"]


def test_invalid_param_has_reason_code(catalog, project):
    handler = _handler(catalog, "code_search")
    data = _j(handler({
        "op": "search", "path": str(project), "query": "foo", "max_results": -1,
    }))
    assert data["status"] == "error"
    assert data["reason_code"] == "invalid_param"
    assert "max_results >= 0" in data["error"]


def _break_ts_query(monkeypatch):
    import tree_sitter

    class _Boom:
        def __init__(self, *args, **kwargs):
            raise ValueError("Invalid node type foo")

    monkeypatch.setattr(tree_sitter, "Query", _Boom)


def test_tree_sitter_query_error_has_example(project, monkeypatch):
    _break_ts_query(monkeypatch)
    # Leerzeichen-Query: hat keinen Bezeichner-Fallback -> Fehlermeldung.
    out = _search_impl(str(project / "mod.py"), query="   ", language="python")
    data = _j(out)
    assert data["status"] == "error"
    assert "Invalid tree-sitter query" in data["error"]
    assert "Example" in data["error"]
    assert "query=" in data["error"]
    assert _ts_query_example("python") in data["error"]

    # Verzeichnis-Pfad: derselbe Fehler mit Beispiel.
    out_dir = _search_impl(str(project), query="   ", language="python")
    data_dir = _j(out_dir)
    assert data_dir["status"] == "error"
    assert "rejected by tree-sitter" in data_dir["error"]
    assert "Example" in data_dir["error"]

    # Falsches Preset nennt Beispiel-Query.
    bad = _j(_search_impl(str(project / "mod.py"), preset="nope", language="python"))
    assert bad["status"] == "error"
    assert "Unknown preset" in bad["error"]
    assert "Example: query=" in bad["error"]


def test_resolve_query_without_args_gives_example():
    out = _j(_resolve_query(None, None, None, "python", "x.py"))
    assert out["status"] == "error"
    assert "Provide 'query', 'preset', or 'pattern'" in out["error"]
    assert "Example for python: query=" in out["error"]
    assert "pattern=" in out["error"]


def test_query_error_reason_code_via_namespace(catalog, project, monkeypatch):
    _break_ts_query(monkeypatch)
    handler = _handler(catalog, "code_search")
    data = _j(handler({
        "op": "search", "path": str(project / "mod.py"), "query": "   ",
        "language": "python",
    }))
    assert data["status"] == "error"
    assert data["reason_code"] == "query_error"
    assert "Example" in data["error"]
