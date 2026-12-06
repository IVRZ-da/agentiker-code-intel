"""R33-Welle 4: die 13 offenen Befunde (0.6.93)."""
from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path

import pytest

from code_intel import _fmt


@contextmanager
def json_mode():
    token = _fmt.set_output_mode("json")
    try:
        yield
    finally:
        _fmt.reset_output_mode(token)


@pytest.fixture()
def git_repo(tmp_path):
    """Kleines Repo mit mod.py + other.py (three call styles)."""
    (tmp_path / ".git").mkdir()
    (tmp_path / "mod.py").write_text("def target():\n    return 1\n", encoding="utf-8")
    (tmp_path / "other.py").write_text(
        "from mod import target\n\n\n"
        "class C:\n"
        "    def run(self):\n"
        "        return self.target()\n\n\n"
        "@target\n"
        "def wrapped():\n"
        "    return 2\n\n\n"
        "def plain():\n"
        "    return target()\n",
        encoding="utf-8",
    )
    return tmp_path


# ── F1: blame (A13) ────────────────────────────────────────────────────


def test_blame_reports_capped_limit():
    from code_intel.tools.blame import code_git_blame_tool

    # Getrackte Datei im Plugin-Repo: nur dort gibt es Blame-Daten.
    target = str(Path(__file__).resolve().parents[1] / "tools" / "blame.py")
    with json_mode():
        data = json.loads(code_git_blame_tool(target, line=0, limit=500))
    assert data["limit"] == 200
    assert data["limit_requested"] == 500
    assert data["limit_capped"] is True


def test_blame_does_not_report_cap_when_within_limit():
    from code_intel.tools.blame import code_git_blame_tool

    target = str(Path(__file__).resolve().parents[1] / "tools" / "blame.py")
    with json_mode():
        data = json.loads(code_git_blame_tool(target, line=0, limit=10))
    assert "limit_capped" not in data


# ── F2: search preset (B11) ────────────────────────────────────────────


def test_unknown_preset_is_an_error(tmp_path):
    from code_intel.tools.search_extractor import _code_search_directory

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    with json_mode():
        data = json.loads(_code_search_directory(tmp_path, preset="gibtsnicht"))
    assert data["status"] == "error"
    assert "gibtsnicht" in data["error"]


# ── F3: testgen jest (B10) ─────────────────────────────────────────────


def test_testgen_jest_does_not_emit_vitest_import(tmp_path):
    from code_intel.tools.testgen import code_generate_tests_tool

    f = tmp_path / "calc.ts"
    f.write_text("export function add(a: number, b: number): number { return a + b; }\n",
                 encoding="utf-8")
    with json_mode():
        test_code = code_generate_tests_tool(str(f), 1, framework="jest")
    assert "vitest" not in test_code
    assert "describe(" in test_code


def test_testgen_vitest_keeps_import(tmp_path):
    from code_intel.tools.testgen import code_generate_tests_tool

    f = tmp_path / "calc2.ts"
    f.write_text("export function add(a: number, b: number): number { return a + b; }\n",
                 encoding="utf-8")
    with json_mode():
        test_code = code_generate_tests_tool(str(f), 1, framework="vitest")
    assert "vitest" in test_code


# ── F3: prepare_rename (B10) ───────────────────────────────────────────


def test_prepare_rename_falls_back_to_symbol_table(git_repo, tmp_path):
    from code_intel.lsp.extra.completion import _prepare_rename_fallback

    result = _prepare_rename_fallback(git_repo / "mod.py", 1, None)
    assert result is not None
    assert result["renameable"] is True
    assert result["placeholder"] == "target"
    assert result["source"] == "symbol-table"


def test_prepare_rename_fallback_returns_none_for_blank_line(git_repo):
    from code_intel.lsp.extra.completion import _prepare_rename_fallback

    (git_repo / "blank.py").write_text("\n\nx = 1\n", encoding="utf-8")
    assert _prepare_rename_fallback(git_repo / "blank.py", 1, None) is None


# ── F4: index / graph_query ────────────────────────────────────────────


def test_index_on_file_is_an_error(tmp_path):
    from code_intel.tools.knowledge_graph import code_index_tool

    f = tmp_path / "single.py"
    f.write_text("x = 1\n", encoding="utf-8")
    with json_mode():
        data = json.loads(code_index_tool(str(f)))
    assert data["status"] == "error"
    assert "Not a directory" in data["error"]


# ── F5: dependency_graph Groesse (C11) ────────────────────────────────


def test_dependency_graph_json_reports_edge_count(tmp_path):
    from code_intel.tools.graph_analysis import code_dependency_graph_tool

    (tmp_path / "a.py").write_text("import b\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("x = 1\n", encoding="utf-8")
    with json_mode():
        data = json.loads(code_dependency_graph_tool(str(tmp_path), format="json"))
    assert "edge_count" in data
    assert data["edge_count"] == len(data["edges"])


# ── F6: explain / timeline ────────────────────────────────────────────


def test_explain_line_outside_file_is_an_error(tmp_path):
    from code_intel.tools.explain_extractor import code_explain_tool

    f = tmp_path / "short.py"
    f.write_text("def a():\n    return 1\n", encoding="utf-8")
    with json_mode():
        data = json.loads(code_explain_tool(str(f), line=999))
    assert data["status"] == "error"
    assert "outside the file" in data["error"]


def test_timeline_zero_max_commits_is_an_error(tmp_path):
    from code_intel.tools.timeline import code_timeline_tool

    f = tmp_path / "t.py"
    f.write_text("def a():\n    return 1\n", encoding="utf-8")
    with json_mode():
        data = json.loads(code_timeline_tool(str(f), line=1, max_commits=0))
    assert data["status"] == "error"
    assert "max_commits" in data["error"]


# ── F7: callers self.method + Dekorator (B7b) ─────────────────────────


def test_callers_ast_tree_finds_method_and_decorator(git_repo):
    from code_intel.lsp.call_hierarchy import _callers_from_ast_tree

    callers = _callers_from_ast_tree(str(git_repo / "mod.py"), 1, None, "python")
    lines = {c["line"] for c in callers}
    assert 6 in lines, callers   # self.target()
    assert 9 in lines, callers   # @target
    assert 15 in lines, callers  # target()


def test_looks_like_call_accepts_decorator():
    from code_intel.lsp.call_hierarchy import _looks_like_call

    assert _looks_like_call("@target", "target", "python") is True
    assert _looks_like_call("@other", "target", "python") is False
    assert _looks_like_call("@pkg.target", "target", "python") is True


def test_impact_file_level_reports_importers(git_repo):
    from code_intel.tools.impact import _impact_file_level

    base = {"path": str(git_repo / "mod.py"), "target": "file"}
    with json_mode():
        data = json.loads(_impact_file_level(git_repo / "mod.py", "python", base, json))
    assert data["reference_type"] == "file-level"
    assert "imports_in_file" in data
    assert "files" in data
    assert any(str(p).endswith("other.py") for p in data["files"])
