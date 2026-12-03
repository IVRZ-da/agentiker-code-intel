"""Fehlerpfade der Dispatcher (0.6.70): fertiger Aufruf statt Belehrung.

Drei gemessene Sackgassen (30 Tage, state.db):
  * ``capsule`` verlangte ``line``, obwohl das Schema ``symbol`` bewarb — 6 Calls.
  * ``op=search query="Symbolname"`` scheiterte immer (Bezeichner ist kein
    tree-sitter-Pattern).
  * "Path not found" nannte keinen Kandidaten — 4 Calls.
"""

from __future__ import annotations

import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

from code_intel import namespaces as ns  # noqa: E402
from code_intel.tools.capsule import CODE_CAPSULE_SCHEMA  # noqa: E402
from code_intel.tools.path_hints import path_error, suggest_paths  # noqa: E402


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


@pytest.fixture()
def project(tmp_path):
    (tmp_path / "mod.py").write_text(
        "def needle_fn(a, b):\n"
        "    return a + b\n\n\n"
        "class Box:\n"
        "    def close(self):\n"
        "        return needle_fn(1, 2)\n",
        encoding="utf-8",
    )
    return tmp_path


class TestCapsuleContract:
    def test_schema_declares_symbol_and_requires_only_path(self):
        params = CODE_CAPSULE_SCHEMA["parameters"]
        assert params["required"] == ["path"]
        assert "symbol" in params["properties"]

    def test_missing_line_and_symbol_names_the_next_call(self, dispatch, project):
        out = json.loads(dispatch["code_search"](
            {"op": "capsule", "path": str(project / "mod.py")}
        ))
        assert out["status"] == "error"
        assert 'op="symbols"' in out["error"], out["error"]

    def test_symbol_resolves_the_line(self, dispatch, project):
        out = json.loads(dispatch["code_search"](
            {"op": "capsule", "path": str(project / "mod.py"), "symbol": "needle_fn"}
        ))
        # LSP-Teile duerfen fehlen (kein Server im Test), der Kern muss stehen.
        assert out.get("status") != "error", out
        assert "needle_fn" in json.dumps(out)

    def test_unknown_symbol_offers_symbols_op(self, dispatch, project):
        out = json.loads(dispatch["code_search"](
            {"op": "capsule", "path": str(project / "mod.py"), "symbol": "gibtsnicht"}
        ))
        assert out["status"] == "error"
        assert 'op="symbols"' in out["error"]


class TestRequiredMessage:
    def test_error_contains_copy_ready_call(self, dispatch):
        out = json.loads(dispatch["code_search"]({"op": "capsule"}))
        assert out["status"] == "error"
        assert "Fertig: code_search" in out["error"]
        assert 'path=<pfad>' in out["error"], out["error"]

    def test_missing_integer_gets_n_placeholder(self, dispatch):
        out = json.loads(dispatch["code_lsp"]({"op": "references", "path": "a.py"}))
        assert out["status"] == "error"
        assert 'line=<N>' in out["error"], out["error"]

    def test_example_call_keeps_given_args(self):
        example = ns._example_call(
            "code_search",
            "capsule",
            {"op": "capsule", "path": "a.py"},
            ["line"],
            {"line": {"type": "integer"}},
        )
        assert example == 'code_search op="capsule" path="a.py" line=<N>'

    def test_example_call_quotes_real_values(self):
        example = ns._example_call(
            "code_lsp", "references", {}, ["path"], {"path": {"type": "string"}}
        )
        assert example == 'code_lsp op="references" path=<pfad>'


class TestSearchFallback:
    def test_identifier_is_searched_as_word(self, dispatch, project):
        out = json.loads(dispatch["code_search"](
            {"op": "search", "path": str(project), "query": "needle_fn"}
        ))
        assert out.get("mode") == "identifier-fallback", out
        assert out["match_count"] >= 2
        assert all("needle_fn" in hit["text"] for hit in out["results"])

    def test_word_boundaries_hold(self, dispatch, project):
        out = json.loads(dispatch["code_search"](
            {"op": "search", "path": str(project), "query": "needle"}
        ))
        assert out["match_count"] == 0

    def test_real_tree_sitter_query_is_untouched(self, dispatch, project):
        out = json.loads(dispatch["code_search"](
            {"op": "search", "path": str(project), "query": "(function_definition) @fn"}
        ))
        assert "mode" not in out or out.get("mode") != "identifier-fallback"
        assert out["match_count"] >= 1

    def test_limit_is_respected(self, dispatch, project):
        out = json.loads(dispatch["code_search"](
            {"op": "search", "path": str(project), "query": "needle_fn", "max_results": 1}
        ))
        assert out["match_count"] == 1


class TestPathHints:
    def test_suggests_file_with_same_name(self, project, monkeypatch):
        monkeypatch.chdir(project)
        hits = suggest_paths("demo/mod.py", bases=[str(project)])
        assert str(project / "mod.py") in hits

    def test_error_mentions_candidate(self, project, monkeypatch):
        monkeypatch.chdir(project)
        msg = path_error("nope/mod.py", bases=[str(project)])
        assert "Path not found" in msg
        assert "Meinten Sie" in msg

    def test_error_without_candidate_gives_tip(self, tmp_path):
        msg = path_error("gibt/es/nicht.py", bases=[str(tmp_path)])
        assert "Path not found" in msg
        assert "Tipp:" in msg
