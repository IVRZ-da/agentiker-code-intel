"""R56-11: CR-only-Quellen — overview-Zeilen und search-Trefferzeilen.

tree-sitter erhoeht ``start_point`` nur an ``\\n``; CR-only-Dateien lieferten
in ``code_search op=overview`` ``total_lines=1`` und alle Symbole auf Zeile 1,
in ``op=search`` alle Treffer auf Zeile 1. ``op=symbols`` war schon korrekt
(R55-06).
"""

from __future__ import annotations

import json

import pytest

CR = b"def a():\r    return b()\r\rdef b():\r    return 1\r"
LF = b"def a():\n    return b()\n\ndef b():\n    return 1\n"
QUERY = "(function_definition name: (identifier) @name) @func"


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


@pytest.fixture()
def files(tmp_path):
    cr = tmp_path / "cr.py"
    cr.write_bytes(CR)
    lf = tmp_path / "lf.py"
    lf.write_bytes(LF)
    return cr, lf


def _sym_lines(symbols):
    out = []
    for s in symbols or []:
        if isinstance(s, dict):
            out.append((s.get("name"), s.get("line"), s.get("end_line")))
        else:
            out.append(s)
    return out


def test_overview_cr_matches_lf(dispatch, files):
    cr, lf = files
    a = json.loads(dispatch["code_search"]({"op": "overview", "path": str(cr)}))
    b = json.loads(dispatch["code_search"]({"op": "overview", "path": str(lf)}))
    assert a["status"] == "ok" and b["status"] == "ok"
    assert a["total_lines"] == b["total_lines"] == 6, (a, b)
    assert _sym_lines(a.get("symbols")) == _sym_lines(b.get("symbols")), (a, b)
    assert _sym_lines(a.get("symbols")) == [("a", 1, 2), ("b", 4, 5)]


def test_search_cr_lines_match_lf(dispatch, files):
    cr, lf = files
    a = json.loads(dispatch["code_search"]({"op": "search", "path": str(cr), "query": QUERY}))
    b = json.loads(dispatch["code_search"]({"op": "search", "path": str(lf), "query": QUERY}))
    assert a["status"] == "ok" and b["status"] == "ok"
    assert [m.get("line") for m in a["results"]] == [m.get("line") for m in b["results"]]
    assert sorted({m.get("line") for m in a["results"]}) == [1, 4]


def test_symbols_cr_stays_correct(dispatch, files):
    cr, _ = files
    d = json.loads(dispatch["code_search"]({"op": "symbols", "path": str(cr)}))
    assert _sym_lines(d.get("symbols")) == [("a", 1, 2), ("b", 4, 5)], d
