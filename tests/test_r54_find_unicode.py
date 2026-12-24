"""Runde 54, Welle 1 — R54-04/09/13: find-Tokenizer, language-Filter, Whitespace-Query.

R54-04: `_query_tokens` nutzte `[A-Za-z0-9_]+` und zerschnitt Umlaute
(`fördern` -> `rdern`) -> still 0 Treffer gegen den FTS5-Index
(`unicode61 remove_diacritics 2`). R54-09: language-Filter war unvalidiert und
case-sensitiv, `candidate_count` fehlte bei 0 Treffern. R54-13:
`workspace_symbols` akzeptierte `query="   "` statt `missing_field`.
"""

from __future__ import annotations

import json

import pytest


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_SEARCH_DIR", str(tmp_path / "idx"))
    root = tmp_path / "repo"
    root.mkdir()
    (root / "demo.py").write_text(
        '# wir wollen foerdern und überprüfen\nX = 1\n', encoding="utf-8"
    )
    (root / "README.md").write_text(
        "# Dokumentation\nWir müssen fördern und überprüfen.\n", encoding="utf-8"
    )
    return root


def test_query_tokens_keep_umlauts_and_fold_diacritics():
    from code_intel.tools.search_index import _query_tokens

    assert _query_tokens("fördern") == ["fordern"]
    assert _query_tokens("überprüfen") == ["uberprufen"]
    assert "rdern" not in _query_tokens("fördern")


def test_find_matches_umlaut_queries_end_to_end(repo):
    from code_intel.tools.search_index import code_find_tool

    out = _json(code_find_tool("fördern", path=str(repo)))
    assert out["status"] == "ok", out
    assert out["hits"], out
    assert out["tokens"] == ["fordern"], out

    out2 = _json(code_find_tool("überprüfen", path=str(repo)))
    assert out2["status"] == "ok", out2
    assert out2["hits"], out2
    assert out2["tokens"] == ["uberprufen"], out2

    # Kontrolle: ASCII-Query mit oe/ue trifft nicht den falschen Index-Eintrag
    out3 = _json(code_find_tool("foerdern", path=str(repo)))
    assert out3["status"] == "ok", out3


def test_find_language_filter_case_insensitive_and_validated(repo):
    from code_intel.tools.search_index import code_find_tool

    ok = _json(code_find_tool("überprüfen", path=str(repo), language="Python"))
    assert ok["status"] == "ok", ok
    assert ok["hits"], ok

    bad = _json(code_find_tool("überprüfen", path=str(repo), language="banana"))
    assert bad["status"] == "error", bad
    assert "language must be one of" in bad["error"], bad

    ts = _json(code_find_tool("überprüfen", path=str(repo), language="typescript"))
    assert ts["status"] == "ok", ts
    assert ts["hits"] == []
    assert ts.get("candidate_count") == 0, ts


def test_find_returns_candidate_count_zero_on_no_hits(repo):
    from code_intel.tools.search_index import code_find_tool

    out = _json(code_find_tool("zzzznichtvorhanden", path=str(repo)))
    assert out["status"] == "ok", out
    assert out["hits"] == []
    assert out["candidate_count"] == 0, out


# --- R54-13: Pflichtfeld mit Leerzeichen umgehen ----------------------------


@pytest.fixture
def namespaces():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


def test_workspace_symbols_whitespace_query_is_missing_field(tmp_path, namespaces):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "m.py").write_text("def alpha():\n    return 1\n\nclass Gamma:\n    pass\n")
    handler = namespaces["code_meta"]

    out = _json(handler({"op": "workspace_symbols", "path": str(proj), "query": "   "}))
    assert out["status"] == "error", out
    assert out.get("reason_code") == "missing_field", out
    assert "query" in out.get("error", ""), out

    out_empty = _json(handler({"op": "workspace_symbols", "path": str(proj), "query": ""}))
    assert out_empty["status"] == "error", out_empty
    assert out_empty.get("reason_code") == "missing_field", out_empty

    # normaler Aufruf bleibt funktionsfaehig
    ok = _json(handler({"op": "workspace_symbols", "path": str(proj), "query": "alpha"}))
    assert ok["status"] == "ok", ok
    assert any(s.get("name") == "alpha" for s in ok.get("symbols", [])), ok
