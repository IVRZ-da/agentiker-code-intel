"""t8: Query-Syntaxfehler mit Zeile/Spalte, Beispiel-Query und Symbol-Hinweis.

Messbasis 30d: 56 von 168 Query-Fehlern waren "Invalid tree-sitter query"
(33 %). Eine kaputte Query lieferte nur die nackte Parser-Meldung; jetzt kommt
Zeile/Spalte, eine gueltige Beispiel-Query der Datei-Sprache und der Hinweis
"fuer Symbolnamen: op=symbols/search" dazu — sowohl im Text-Fallback als auch
in der Fehlermeldung.
"""

from __future__ import annotations

import json

import pytest

pytest.importorskip("tree_sitter", reason="tree-sitter not installed")

from code_intel.tools import search_extractor as se  # noqa: E402

FIXTURE = (
    "import os\n"
    "def alpha(x):\n"
    "    return helper(x) + 1\n"
    "def helper(y):\n"
    "    return y * 2\n"
)


def _as_dict(out):
    if isinstance(out, dict):
        return out
    return json.loads(out)


def _file(tmp_path):
    p = tmp_path / "mod.py"
    p.write_text(FIXTURE, encoding="utf-8")
    return p


def test_validate_query_syntax_detects_bad_query_with_position():
    assert se.validate_query_syntax("(call function: (identifier) @func) @call", "python") is None
    bad = se.validate_query_syntax("(call @c", "python")
    assert bad is not None
    assert "Invalid" in bad["message"]
    assert isinstance(bad["line"], int) and bad["line"] >= 1
    assert isinstance(bad["column"], int) and bad["column"] >= 1
    assert "row" in bad and "column_zero_based" in bad
    assert bad["language"] == "python"
    assert bad["example_query"] == se._ts_query_example("python")
    assert "op=symbols/search" in bad["hint"]


def test_single_file_broken_query_gets_position_example_and_hint(tmp_path):
    p = _file(tmp_path)
    data = _as_dict(se.code_search_tool(path=str(p), query="(call @c"))
    qe = data.get("query_error")
    assert qe, data
    assert isinstance(qe["line"], int) and isinstance(qe["column"], int)
    assert qe["example_query"] == se._ts_query_example("python")
    assert data.get("example_query") == se._ts_query_example("python")
    assert "op=symbols/search" in data.get("hint", "")
    assert "search_files" not in json.dumps(data, ensure_ascii=False)
    assert "tree_sitter_error" in data


def test_directory_broken_query_gets_position_example_and_hint(tmp_path):
    _file(tmp_path)
    data = _as_dict(se.code_search_tool(path=str(tmp_path), query="(call @c"))
    qe = data.get("query_error")
    assert qe, data
    assert isinstance(qe["line"], int) and isinstance(qe["column"], int)
    assert qe["example_query"] == se._ts_query_example("python")
    assert "op=symbols/search" in data.get("hint", "")
    assert "tree_sitter_error" in data


def _break_ts_query(monkeypatch):
    import tree_sitter

    class _Boom:
        def __init__(self, *args, **kwargs):
            raise ValueError("Invalid syntax at row 0, column 4")

    monkeypatch.setattr(tree_sitter, "Query", _Boom)


def test_whitespace_query_error_names_position_and_symbols_hint(tmp_path, monkeypatch):
    _break_ts_query(monkeypatch)
    p = _file(tmp_path)
    data = _as_dict(se.code_search_tool(path=str(p), query="   "))
    assert data["status"] == "error"
    err = data["error"]
    assert "Invalid tree-sitter query" in err
    assert "Example for python:" in err
    assert se._ts_query_example("python") in err
    assert "Zeile 1, Spalte 5" in err
    assert "op=symbols/search" in err


def test_directory_whitespace_query_error_has_hint(tmp_path, monkeypatch):
    _break_ts_query(monkeypatch)
    _file(tmp_path)
    data = _as_dict(se.code_search_tool(path=str(tmp_path), query="   "))
    assert data["status"] == "error"
    err = data["error"]
    assert "rejected by tree-sitter" in err
    assert "Zeile 1, Spalte 5" in err
    assert "Example" in err
    assert "op=symbols/search" in err


def test_valid_query_still_works(tmp_path):
    p = _file(tmp_path)
    data = _as_dict(se.code_search_tool(
        path=str(p), query="(call function: (identifier) @func) @call",
    ))
    assert data.get("match_count", 0) >= 1
    assert "query_error" not in data


# ── Review t8 Runde 1 ───────────────────────────────────────────────────────


def test_tsx_example_uses_typescript_grammar():
    assert se._ts_query_example("tsx") == se._ts_query_example("typescript")
    lang = se._get_language("tsx")
    if lang is None:
        pytest.skip("tsx grammar not installed")
    from tree_sitter import Query

    Query(lang, se._ts_query_example("tsx"))


def test_directory_truncated_fallback_merges_hints(tmp_path):
    _file(tmp_path)
    (tmp_path / "hit.py").write_text("# (call @c\n", encoding="utf-8")
    data = _as_dict(se.code_search_tool(
        path=str(tmp_path), query="(call @c", max_results=1,
    ))
    assert data.get("truncated") is True
    assert data.get("query_error")
    hint = data.get("hint", "")
    assert "op=symbols/search" in hint
    assert "max_results" in hint


def test_empty_directory_broken_query_reports_syntax(tmp_path):
    data = _as_dict(se.code_search_tool(path=str(tmp_path), query="(call @c"))
    assert data["status"] == "error"
    err = data["error"]
    assert "Invalid tree-sitter query" in err
    assert "Zeile" in err and "Spalte" in err
    assert "Example" in err
    assert "op=symbols/search" in err


def test_typescript_directory_valid_query_without_matches_is_no_matches(tmp_path):
    if se._get_language("typescript") is None:
        pytest.skip("typescript grammar not installed")
    (tmp_path / "app.ts").write_text("const x = 1;\n", encoding="utf-8")
    data = _as_dict(se.code_search_tool(
        path=str(tmp_path), query="(call_expression) @c",
    ))
    assert data.get("status") == "ok", data
    assert "Invalid tree-sitter query" not in json.dumps(data)
    assert data.get("match_count") == 0


def test_query_error_without_position_says_unbekannt():
    details = se._ts_query_error_details("Unexpected EOF", "python")
    assert details["line"] is None and details["column"] is None
    assert "Zeile/Spalte unbekannt" in details["hint"]
    data = se._with_query_error_fields({"status": "ok"}, details)
    assert data["query_error_text"].startswith("Zeile/Spalte unbekannt")
    assert "op=symbols/search" in data["hint"]
