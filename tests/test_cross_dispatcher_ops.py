"""t7: Falsche Dispatcher-Ops umleiten.

Messbasis 30d: 33 ungueltige op-Calls (1,0%) — das Modell waehlt den richtigen
Op-Namen, aber den falschen Dispatcher (code_search op=references) oder einen
Kurz-Alias (code_git op=blame). Der Dispatcher leitet in genau eine andere
Gruppe um, wenn die op dort eindeutig existiert, aliasiert eindeutige Suffixe
und faellt bei fehlender op ('-') auf den Default (code_search: search).
"""

from __future__ import annotations

import json

import pytest

from code_intel import namespaces as ns


@pytest.fixture(scope="module")
def handlers():
    from code_intel import _register_ast_tools, _register_bughunt
    from code_intel.lsp.handlers import register_lsp_tools

    ns.reset_catalog()
    cat = ns.build_catalog(_register_ast_tools, register_lsp_tools, _register_bughunt)
    specs = ns.build_tool_specs(cat)
    return {spec["name"]: spec["handler"] for spec in specs}


@pytest.fixture()
def py_file(tmp_path):
    p = tmp_path / "sample.py"
    p.write_text("def alpha(x):\n    return x + 1\n", encoding="utf-8")
    return p


def _envelope(out: str) -> dict:
    try:
        data = json.loads(out)
    except (json.JSONDecodeError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def test_references_redirects_code_search_to_code_lsp(handlers, py_file):
    out = handlers["code_search"]({
        "op": "references", "path": str(py_file), "line": 1, "symbol": "alpha",
    })
    assert "op gehoert zu code_lsp — dort ausgefuehrt" in out
    assert "unknown op" not in out


def test_unused_finder_redirects_code_search_to_code_review(handlers, py_file):
    out = handlers["code_search"]({"op": "unused_finder", "path": str(py_file.parent)})
    assert "op gehoert zu code_review — dort ausgefuehrt" in out
    assert "unknown op" not in out


def test_diagnostics_redirects_code_search_to_code_lsp(handlers, py_file):
    out = handlers["code_search"]({"op": "diagnostics", "path": str(py_file)})
    assert "op gehoert zu code_lsp — dort ausgefuehrt" in out
    assert "unknown op" not in out


def test_blame_aliases_git_blame_in_same_group(handlers, py_file):
    out = handlers["code_git"]({"op": "blame", "path": str(py_file), "line": 1})
    assert "op gehoert zu code_git — dort ausgefuehrt" in out
    assert "unknown op" not in out


def test_stats_redirects_code_meta_to_bughunt(handlers):
    out = handlers["code_meta"]({"op": "stats"})
    assert "op gehoert zu bughunt — dort ausgefuehrt" in out
    assert "unknown op" not in out


def test_missing_op_defaults_to_search(handlers, py_file):
    out = handlers["code_search"]({"query": "alpha", "path": str(py_file.parent)})
    data = _envelope(out)
    assert "op fehlte — Default 'search' in code_search ausgefuehrt" in out
    assert data.get("status") != "error", out[:300]


def test_dash_op_defaults_to_search(handlers, py_file):
    out = handlers["code_search"]({
        "op": "-", "query": "alpha", "path": str(py_file.parent),
    })
    assert "op fehlte — Default 'search' in code_search ausgefuehrt" in out
    assert _envelope(out).get("status") != "error"


def test_unknown_op_stays_error(handlers, py_file):
    out = handlers["code_search"]({"op": "does_not_exist_xyz", "path": str(py_file)})
    data = _envelope(out)
    assert data.get("status") == "error"
    assert "unknown op" in out


# ── Review t7 Runde 1 ───────────────────────────────────────────────────────


def test_forward_with_host_session_kwarg_no_hunt_id_confusion(handlers):
    out = handlers["code_search"](
        {"op": "history"}, session_id="local-" + "a" * 64,
    )
    assert "op gehoert zu bughunt — dort ausgefuehrt" in out
    assert "ungueltige hunt_id" not in out
    assert "local-" not in out


def test_forward_preserves_op_owned_format_tree(handlers, py_file):
    out = handlers["code_search"]({
        "op": "call_hierarchy", "path": str(py_file), "line": 1, "format": "tree",
    })
    assert "op gehoert zu code_graph — dort ausgefuehrt" in out
    assert "unsupported format" not in out
    data = _envelope(out)
    assert data.get("format") != "json"


def test_forward_accepts_target_owned_format_markdown(handlers, py_file):
    out = handlers["code_meta"]({
        "op": "report", "format": "markdown", "path": str(py_file),
    })
    assert "op gehoert zu bughunt — dort ausgefuehrt" in out
    assert "unsupported format" not in out


def test_exact_cross_group_match_beats_suffix_alias(handlers, py_file):
    out = handlers["code_lsp"]({"op": "rename", "path": str(py_file), "line": 1})
    assert "op gehoert zu code_edit — dort ausgefuehrt" in out
    assert "op gehoert zu code_lsp" not in out


def test_symbols_from_code_meta_goes_to_code_search(handlers, py_file):
    out = handlers["code_meta"]({"op": "symbols", "path": str(py_file)})
    assert "op gehoert zu code_search — dort ausgefuehrt" in out


def test_multiple_owner_op_reports_candidates(handlers, py_file):
    out = handlers["code_search"]({"op": "export", "path": str(py_file)})
    data = _envelope(out)
    assert data.get("status") == "error"
    assert "multiple" in out
    assert "bughunt" in out and "code_meta" in out


# ── Review t7 Runde 2 ───────────────────────────────────────────────────────


def test_forward_resolves_relative_path_via_host_session_cwd(handlers, tmp_path, monkeypatch):
    from code_intel import hooks

    (tmp_path / "sample.py").write_text("def alpha(x):\n    return x\n", encoding="utf-8")
    monkeypatch.setattr(hooks, "_session_cwd", lambda sid: str(tmp_path))
    out = handlers["code_search"](
        {"op": "definition", "path": "sample.py", "line": 1},
        session_id="sess-rel",
    )
    assert "op gehoert zu code_lsp — dort ausgefuehrt" in out
    assert "Path not found" not in out


def test_forward_keeps_user_session_id_alias_as_hunt_id(handlers):
    out = handlers["code_search"](
        {"op": "list", "session_id": "6038c12b-159"},
        session_id="local-" + "b" * 64,
    )
    assert "op gehoert zu bughunt — dort ausgefuehrt" in out
    assert "requires hunt_id" not in out
    assert "local-" not in out


def test_forward_does_not_inject_format_when_target_owns_format(handlers, py_file):
    out = handlers["code_search"]({
        "op": "dependency_graph", "path": str(py_file.parent),
    })
    assert "op gehoert zu code_graph — dort ausgefuehrt" in out
    assert '"format": "json"' not in out
