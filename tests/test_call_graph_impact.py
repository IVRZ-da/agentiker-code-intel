"""Tests fuer t7: persistenter Call-Graph (calls/implements) + impact/blast_radius."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from code_intel._call_graph import (
    analyze_symbol_impact,
    callers_of,
    compute_risk_score,
    ensure_call_graph,
    extract_file_call_graph,
    is_test_path,
)
from code_intel.tools.graph_analysis import code_hot_paths_tool
from code_intel.tools.impact import code_blast_radius_tool, code_impact_tool
from code_intel.tools.knowledge_graph import code_index_tool


@pytest.fixture(autouse=True)
def _cg_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_CALLGRAPH_DIR", str(tmp_path / "cg"))


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "util.py").write_text(
        "def leaf():\n    return 1\n\n\ndef standalone():\n    return 2\n"
    )
    (root / "mid.py").write_text(
        "from util import leaf\n\n\ndef mid():\n    return leaf()\n"
    )
    (root / "top.py").write_text(
        "from mid import mid\n\n\ndef top():\n    return mid()\n"
    )
    tests = root / "tests"
    tests.mkdir()
    (tests / "test_util.py").write_text(
        "from util import leaf\n\n\ndef test_leaf():\n    assert leaf() == 1\n"
    )
    return root


def test_extract_python_calls_and_implements():
    src = (
        b"class Base:\n    pass\n\n\nclass Child(Base):\n"
        b"    def run(self):\n        return helper()\n\n\ndef helper():\n    return 1\n"
    )
    defs, calls = extract_file_call_graph(src, "x.py", "python")
    names = {d["name"] for d in defs}
    assert {"Base", "Child", "run", "helper"} <= names
    pairs = {(c["src_name"], c["dst_name"], c["kind"]) for c in calls}
    assert ("run", "helper", "calls") in pairs
    assert ("Child", "Base", "implements") in pairs


def test_extract_ts_class_extends_and_call():
    src = (
        b"class Animal {}\n"
        b"class Dog extends Animal {\n"
        b"  bark() { return speak('woof'); }\n"
        b"}\n"
        b"function speak(x: string) { return x; }\n"
    )
    defs, calls = extract_file_call_graph(src, "a.ts", "typescript")
    pairs = {(c["src_name"], c["dst_name"], c["kind"]) for c in calls}
    assert ("Dog", "Animal", "implements") in pairs
    assert ("bark", "speak", "calls") in pairs
    assert any(d["name"] == "Dog" for d in defs)


def test_index_incremental_by_sha_and_removal(repo):
    first = ensure_call_graph(repo)
    assert first["files"] == 4 and first["changed"] == 4
    assert first["defs"] >= 4 and first["calls"] >= 3
    second = ensure_call_graph(repo)
    assert second["changed"] == 0 and second["files"] == 4

    # Gleiche Dateigroesse, neuer Inhalt: SHA-256 erkennt die Aenderung.
    mid = repo / "mid.py"
    mid.write_text(mid.read_text().replace("def mid():", "def mia():"))
    third = ensure_call_graph(repo)
    assert third["changed"] == 1
    res = callers_of(repo, "leaf", depth=2)
    assert ("mid.py", "mia") in {(e["file"], e["caller"]) for e in res["direct"]}

    (repo / "top.py").unlink()
    fourth = ensure_call_graph(repo)
    assert fourth["removed"] == 1 and fourth["files"] == 3


def test_callers_and_transitive_depth(repo):
    res = callers_of(repo, "leaf", depth=3)
    direct = {(e["file"], e["caller"]) for e in res["direct"]}
    assert ("mid.py", "mid") in direct
    assert ("tests/test_util.py", "test_leaf") in direct
    level2 = res["transitive"]["levels"]["2"]
    assert [(e["file"], e["caller"]) for e in level2] == [("top.py", "top")]
    assert res["transitive"]["total"] == 1


def test_analyze_symbol_impact_tests_and_risk(repo):
    (repo / "impl.py").write_text(
        "class Base:\n    pass\n\n\nclass Child(Base):\n    pass\n"
    )
    data = analyze_symbol_impact(str(repo / "util.py"), "leaf", depth=3)
    assert data["direct_callers"]["count"] == 2
    assert data["transitive_callers"]["count"] == 1
    assert any(t.endswith("tests/test_util.py") for t in data["affected_tests"])
    assert data["risk_score"] == 26
    assert data["risk_level"] == "medium"

    impl = analyze_symbol_impact(str(repo / "impl.py"), "Base", depth=2)
    assert impl["implementers"]["count"] == 1
    assert impl["implementers"]["items"][0]["caller"] == "Child"


def test_risk_score_bounds_and_levels():
    assert compute_risk_score() == {"score": 0, "level": "low"}
    assert compute_risk_score(direct=1, tests=1) == {"score": 12, "level": "low"}
    med = compute_risk_score(direct=1, transitive=8, implementers=1, tests=1)
    assert med['level'] == "medium"
    high = compute_risk_score(direct=4, transitive=20, implementers=2, tests=0)
    assert high == {"score": 100, "level": "high"}


def test_is_test_path():
    assert is_test_path("tests/test_x.py")
    assert is_test_path("src/a.test.ts")
    assert is_test_path("pkg/foo_test.go")
    assert not is_test_path("src/app.py")
    assert not is_test_path("testing/helpers.py")


def test_callers_of_empty_symbol(tmp_path):
    data = callers_of(str(tmp_path), "", depth=2)
    assert data["direct"] == []
    assert data["transitive"]["total"] == 0
    assert data["implementers"] == []


def test_blast_radius_uses_call_graph(repo):
    with (
        patch("code_intel.lsp_bridge.get_lsp_manager") as mock_get_mgr,
        patch("code_intel.tools.impact.code_tests_for_symbol_tool") as mock_tests,
    ):
        manager = MagicMock()
        manager.get_bridge.return_value = None
        mock_get_mgr.return_value = manager
        mock_tests.return_value = json.dumps({"test_files": []})

        out = code_blast_radius_tool(path=str(repo / "util.py"), line=1, depth=3)

    data = json.loads(out)
    cg = data["call_graph"]
    assert cg["direct_callers"]["count"] == 2
    assert cg["transitive_callers"]["count"] == 1
    assert any(t.endswith("test_util.py") for t in cg["affected_tests"])
    assert data["impact"] == "MEDIUM"
    assert data["risk_score"] == cg["risk_score"]
    assert data["risk_level"] == cg["risk_level"]
    assert data["test_coverage"]["count"] >= 1


def test_impact_tool_reports_call_graph(repo):
    bridge = MagicMock()
    bridge.ensure_initialized.return_value = True
    bridge.find_references.return_value = [
        {"uri": f"file://{repo / 'mid.py'}",
         "range": {"start": {"line": 4, "character": 0}}},
    ]
    manager = MagicMock()
    manager.get_bridge.return_value = bridge
    with patch("code_intel.lsp_bridge.get_lsp_manager", return_value=manager):
        out = code_impact_tool(path=str(repo / "util.py"), line=1)

    data = json.loads(out)
    assert data["call_graph"]["direct_callers"]["count"] == 2
    assert 0 <= data["call_graph"]["risk_score"] <= 100
    assert data["call_graph"]["risk_level"] in ("low", "medium", "high")
    assert data["risk_level"] in ("low", "medium", "high")


def test_hot_paths_and_index_expose_call_graph(repo):
    hot = json.loads(code_hot_paths_tool(path=str(repo), top_n=5))
    spots = {s["function"]: s["callers"] for s in hot["call_hot_spots"]}
    assert spots.get("leaf", 0) >= 2

    idx = json.loads(code_index_tool(str(repo), depth=5))
    cg = idx["call_graph"]
    assert cg["files"] == 4
    assert cg["calls"] >= 3
    assert cg["cache"].endswith(".db") and "callgraph_" in cg["cache"]
