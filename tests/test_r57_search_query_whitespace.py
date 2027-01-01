"""R57-11: Leerzeichen-query gilt wie fehlend statt still ok/0 Treffer.

Vorher war ``query="   "`` truthy und lief als tree-sitter-Query durch ->
status ok, hint; die "Provide 'query'-Meldung fehlte.
"""

from __future__ import annotations

import json
from pathlib import Path

from code_intel.tools import search_extractor

REPO = str(Path(__file__).resolve().parent.parent)


def test_resolve_query_behaelt_whitespace_ohne_alternative():
    out = search_extractor._resolve_query("   ", None, None, "python", "x.py")
    assert out == "   ", out


def test_leerzeichen_query_faellt_auf_preset_zurueck():
    out = search_extractor._resolve_query("  ", "function_calls", None, "python", "x.py")
    assert "Provide 'query'" not in out, out[:200]
    assert "(" in out, out[:200]


def test_normale_query_bleibt_unveraendert():
    out = search_extractor._resolve_query(
        "(identifier) @x", None, None, "python", "x.py",
    )
    assert out == "(identifier) @x", out


def test_code_search_tool_mit_leerzeichen_query(tmp_path):
    f = tmp_path / "m.py"
    f.write_text("def f():\n    return 1\n", encoding="utf-8")
    out = search_extractor.code_search_tool(str(f), query="   ")
    data = json.loads(out)
    assert data["status"] == "error", data
    assert "query is empty" in data["error"], data


def test_directory_leerzeichen_query_meldet_fehler(tmp_path):
    (tmp_path / "m.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    out = search_extractor.code_search_tool(str(tmp_path), query="   ")
    data = json.loads(out)
    assert data["status"] == "error", data
    assert "query is empty" in json.dumps(data, ensure_ascii=False), data
