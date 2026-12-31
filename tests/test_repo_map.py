"""Tests fuer t8: Repo-Map (code_meta op=repo_map, tools/repo_map.py)."""

from __future__ import annotations

import json

import pytest

from code_intel.tools import repo_map as rm
from code_intel.tools.repo_map import (
    _pagerank,
    _render_file,
    code_repo_map_tool,
)


@pytest.fixture(scope="module", autouse=True)
def _dispatcher_surface():
    """t2 (0.6.176): Default ist die Einzel-Tool-Flaeche; diese Tests pruefen die
    Dispatcher-Flaeche -> Namespace-Modus an, Katalog-Cache davor/danach leer."""
    import os as _os

    import code_intel.namespaces as _ns

    _prev = _os.environ.get("CODE_INTEL_NAMESPACES")
    _os.environ["CODE_INTEL_NAMESPACES"] = "1"
    _ns.reset_catalog()
    yield
    _ns.reset_catalog()
    if _prev is None:
        _os.environ.pop("CODE_INTEL_NAMESPACES", None)
    else:
        _os.environ["CODE_INTEL_NAMESPACES"] = _prev


@pytest.fixture(autouse=True)
def _cg_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_CALLGRAPH_DIR", str(tmp_path / "cg"))


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "core.py").write_text(
        "def core_fn():\n    return 1\n\n\ndef helper_a():\n    return core_fn()\n"
    )
    (root / "service.py").write_text(
        "from core import core_fn\n\n\nclass Service:\n    def run(self):\n"
        "        return core_fn()\n\n    def stop(self):\n        return 0\n\n\n"
        "def service_entry():\n    return Service().run()\n"
    )
    (root / "api.py").write_text(
        "from service import service_entry\n\n\ndef handle():\n    return service_entry()\n"
    )
    (root / "leaf.py").write_text("def lonely():\n    return 2\n")
    tests = root / "tests"
    tests.mkdir()
    (tests / "test_service.py").write_text(
        "from service import service_entry\n\n\ndef test_entry():\n"
        "    assert service_entry() is not None\n"
    )
    for i in range(8):
        (root / f"mod{i}.py").write_text(
            f"from core import core_fn\n\n\ndef f{i}():\n    return core_fn()\n"
        )
    return root


def _load(out: str) -> dict:
    data = json.loads(out)
    assert data.get("status") in ("ok", "error"), data
    return data


def test_repo_map_basic(repo):
    data = _load(code_repo_map_tool(str(repo)))
    assert data["status"] == "ok"
    text = data["map"]
    assert "service.py:" in text and "core.py:" in text
    assert "class Service" in text
    assert "    def run(self)" in text
    assert "def service_entry" in text
    assert data["total_files"] == 12  # 4 Kern + 8 Filler, ohne tests/
    assert "tests/test_service.py" not in text
    assert data["estimated_tokens"] <= data["budget_tokens"]
    assert data["included_files"] >= 2
    assert data["top_files"] and "file" in data["top_files"][0]
    assert data["ranking"].startswith("pagerank")


def test_include_tests_flag(repo):
    default = _load(code_repo_map_tool(str(repo)))
    with_tests = _load(code_repo_map_tool(str(repo), include_tests=True))
    assert with_tests["total_files"] == default["total_files"] + 1
    assert "tests/test_service.py:" in with_tests["map"]


def test_focus_biases_ranking(repo):
    by_path = _load(code_repo_map_tool(str(repo), focus="leaf"))
    assert by_path["top_files"][0]["file"] == "leaf.py"
    assert by_path["personalized"] is True

    by_symbol = _load(code_repo_map_tool(str(repo), focus="Service"))
    assert by_symbol["top_files"][0]["file"] == "service.py"

    by_helper = _load(code_repo_map_tool(str(repo), focus="helper_a"))
    assert by_helper["top_files"][0]["file"] == "core.py"


def test_token_budget_truncates(repo):
    data = _load(code_repo_map_tool(str(repo), max_tokens=50))
    assert data["budget_tokens"] == 50
    assert data["estimated_tokens"] <= 50
    assert data["dropped_files"] > 0
    assert data["included_files"] < data["total_files"]
    assert "omitted" in data["map"]


def test_scope_elision_rendering():
    rows = [
        {"name": "Service", "kind": "class", "line": 1, "end_line": 8},
        {"name": "run", "kind": "method", "line": 2, "end_line": 3},
        {"name": "stop", "kind": "method", "line": 5, "end_line": 6},
        {"name": "entry", "kind": "function", "line": 10, "end_line": 11},
    ]
    texts = {
        1: "class Service:", 2: "    def run(self):",
        5: "    def stop(self):", 10: "def entry():",
    }
    full = _render_file("s.py", rows, texts, elided=False)
    assert "class Service:" in full and "    def run(self):" in full
    assert "def entry():" in full
    elided = _render_file("s.py", rows, texts, elided=True)
    assert "class Service:" in elided and "def entry():" in elided
    assert "    def run(self):" not in elided
    assert "2 methods elided" in elided


def test_pagerank_path_graph_and_personalization():
    files = ["a.py", "b.py", "c.py"]
    adj = {
        "a.py": {"b.py": 1.0},
        "b.py": {"a.py": 1.0, "c.py": 1.0},
        "c.py": {"b.py": 1.0},
    }
    ranks = _pagerank(files, adj)
    assert ranks["b.py"] > ranks["a.py"] and ranks["b.py"] > ranks["c.py"]
    personal = {"a.py": 100.0, "b.py": 0.01, "c.py": 0.01}
    focused = _pagerank(files, adj, personal)
    assert focused["a.py"] > focused["c.py"]  # Personalisierung bricht die Symmetrie


def test_errors(tmp_path, repo):
    assert _load(code_repo_map_tool(str(tmp_path / "nope")))["status"] == "error"
    single = repo / "core.py"
    err = _load(code_repo_map_tool(str(single)))
    assert err["status"] == "error" and "Not a directory" in err["error"]
    empty = tmp_path / "empty"
    empty.mkdir()
    assert _load(code_repo_map_tool(str(empty)))["status"] == "error"
    assert _load(code_repo_map_tool(str(repo), max_tokens=0))["status"] == "error"


def test_namespace_registration_and_dispatch(repo):
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools
    from code_intel.tools import op_meta

    ns.reset_catalog()
    catalog = ns.build_catalog(
        __import__("code_intel")._register_ast_tools, register_lsp_tools
    )
    specs = {s["name"]: s for s in ns.build_tool_specs(catalog)}
    enum = specs["code_meta"]["schema"]["parameters"]["properties"]["op"]["enum"]
    assert "repo_map" in enum
    assert op_meta.validate_against(catalog) == []
    out = specs["code_meta"]["handler"]({
        "op": "repo_map", "path": str(repo), "max_tokens": 400,
    })
    data = json.loads(out)
    assert data["status"] == "ok", data
    assert "core.py:" in data["map"]


def test_estimate_tokens_unit():
    assert rm._estimate_tokens("abcd") == 1
    assert rm._estimate_tokens("abcde") == 2
    assert rm._estimate_tokens("") == 1
