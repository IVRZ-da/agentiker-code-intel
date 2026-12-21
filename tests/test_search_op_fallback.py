"""R32: ``op=search`` darf an einem Nicht-Pattern nicht scheitern.

Gemessen in ``state.db`` (30 Tage, 217 search-Calls): 34 endeten mit
"Invalid tree-sitter query". Ausloeser war die Wortgrenzen-Pruefung
``re.fullmatch(r"[A-Za-z_][\\w.]*", query)``: jeder Treffer mit Bindestrich,
Leerzeichen oder ``*`` ("tree-sitter", "def run", "code_*") fiel durch und
bekam eine Belehrung statt eines Ergebnisses. Sprache: Deutsch.
"""

from __future__ import annotations

import json

import pytest

from code_intel.tools import search_extractor as se

FIXTURE = '''"""Fixture mit Bindestrich im Text."""
import os


def detect_language(path):
    """Nutzt tree-sitter ueber die Bridge."""
    return os.path.basename(path)


class Handler:
    def run(self):
        return detect_language("x.py")
'''


def _as_dict(result) -> dict:
    """Handler liefern dict oder JSON-String (je nach _fmt-Modus)."""
    if isinstance(result, dict):
        return result
    return json.loads(result)


# ===========================================================================
# Erkennung: Pattern vs. Text
# ===========================================================================


@pytest.mark.parametrize("query", ["(call) @c", "(function_definition)", "x @cap"])
def test_ts_syntax_is_recognized(query):
    assert se._looks_like_ts_query(query) is True


@pytest.mark.parametrize(
    "query", ["tree-sitter", "def run", "code_*", "createTask", "Symbol fehlt", ""]
)
def test_plain_text_is_not_ts_syntax(query):
    assert se._looks_like_ts_query(query) is False


def test_plain_identifier_detection():
    assert se._is_plain_identifier("createTask") is True
    assert se._is_plain_identifier("os.path") is True
    assert se._is_plain_identifier("tree-sitter") is False
    assert se._is_plain_identifier("def run") is False
    assert se._is_plain_identifier("code_*") is False


# ===========================================================================
# Einzelne Datei
# ===========================================================================


def test_single_file_hyphenated_query_returns_matches(tmp_path):
    """Der Fehlerfall aus der Messung: "tree-sitter" auf einer Datei."""
    target = tmp_path / "a.py"
    target.write_text(FIXTURE)

    res = _as_dict(se.code_search_tool(path=str(target), query="tree-sitter"))

    assert res.get("status") == "ok", res
    assert res["mode"] == "text-fallback"
    assert res["match_count"] >= 1
    assert "Teilstring" in res["note"]


def test_single_file_identifier_keeps_word_boundary_mode(tmp_path):
    target = tmp_path / "a.py"
    target.write_text(FIXTURE)

    res = _as_dict(se.code_search_tool(path=str(target), query="detect_language"))

    assert res.get("status") == "ok", res
    assert res["mode"] == "identifier-fallback"
    assert res["match_count"] >= 2  # Definition + zwei Aufrufe


def test_single_file_phrase_with_space(tmp_path):
    target = tmp_path / "a.py"
    target.write_text(FIXTURE)

    res = _as_dict(se.code_search_tool(path=str(target), query="def run"))

    assert res.get("status") == "ok", res
    assert res["mode"] == "text-fallback"
    assert res["match_count"] == 1


def test_real_tree_sitter_query_still_works(tmp_path):
    """Regression: ein echtes Pattern darf NICHT in den Text-Fallback rutschen."""
    target = tmp_path / "a.py"
    target.write_text(FIXTURE)

    res = _as_dict(se.code_search_tool(path=str(target), query="(call) @c"))

    assert res.get("status") == "ok", res
    assert "mode" not in res, res
    assert res["match_count"] >= 1


def test_broken_ts_pattern_falls_back_to_text_search(tmp_path):
    """0.6.152: kaputte Klammer-Syntax ist kein Fehler mehr — Textsuche + Fehlerfeld.

    Vorher: status error + "Check the pattern syntax … use search_files" —
    die Meldung warb fuer das Konkurrenz-Tool (38 Faelle in 30 Tagen).
    """
    target = tmp_path / "a.py"
    target.write_text(FIXTURE)

    res = _as_dict(se.code_search_tool(path=str(target), query="(call @c"))

    assert res.get("status") == "ok", res
    assert res["mode"] == "text-fallback"
    assert "tree_sitter_error" in res, "Kompilierfehler muss sichtbar bleiben"
    assert "als Text gesucht" in res.get("note", "")
    assert "search_files" not in json.dumps(res, ensure_ascii=False)


def test_paren_query_finds_substring(tmp_path):
    """Der haeufige Fall: der Agent tippt "detect_language(" statt ohne Klammer."""
    target = tmp_path / "a.py"
    target.write_text(FIXTURE)

    res = _as_dict(se.code_search_tool(path=str(target), query="detect_language("))

    assert res.get("status") == "ok", res
    assert res["mode"] == "text-fallback"
    assert res["match_count"] == 2  # def + call


# ===========================================================================
# Verzeichnis
# ===========================================================================


def test_directory_hyphenated_query(tmp_path):
    (tmp_path / "a.py").write_text(FIXTURE)
    (tmp_path / "b.py").write_text("x = 1  # kein Treffer\n")

    res = _as_dict(se.code_search_tool(path=str(tmp_path), query="tree-sitter"))

    assert res.get("status") == "ok", res
    assert res["mode"] == "text-fallback"
    assert res["match_count"] >= 1
    assert all("a.py" in hit["path"] for hit in res["results"])


def test_directory_identifier_query(tmp_path):
    (tmp_path / "a.py").write_text(FIXTURE)
    (tmp_path / "b.py").write_text("detect_language(1)\n")

    res = _as_dict(se.code_search_tool(path=str(tmp_path), query="detect_language"))

    assert res.get("status") == "ok", res
    assert res["mode"] == "identifier-fallback"
    assert res["match_count"] >= 3


def test_directory_broken_ts_pattern_falls_back(tmp_path):
    """0.6.152: auch im Verzeichnis ist ein Kompilierfehler kein Sackgassen-Fehler."""
    (tmp_path / "a.py").write_text(FIXTURE)
    res = _as_dict(se.code_search_tool(path=str(tmp_path), query="(call @c"))
    assert res.get("status") == "ok", res
    assert res["mode"] == "text-fallback"
    assert "tree_sitter_error" in res
