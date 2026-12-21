"""Fehler-Vertraege: „nichts gefunden" darf nicht wie „Fehler" aussehen.

Bughunt Runde 9 hat 14 Befunde derselben Form gefunden — ``status: ok`` bei
einem Ergebnis, das der Aufrufer nicht einordnen kann. Diese Datei sammelt die
Vertraege, die daraus geworden sind, und waechst mit Welle 2.
"""

from __future__ import annotations

import json

import pytest


def _payload(out: str) -> dict:
    data = json.loads(out)
    assert isinstance(data, dict)
    return data


class TestUnusedFinderPath:
    """R9-04: Tippfehler im Pfad ergab ``total_unused: 0`` = »Projekt sauber«."""

    @pytest.fixture(scope="class")
    def tool(self):
        from code_intel.tools.unused import code_unused_finder_tool

        return code_unused_finder_tool

    def test_missing_path_is_an_error(self, tool):
        data = _payload(tool("/gibt/es/nicht/r9probe"))
        assert data["status"] == "error"
        assert "path not found" in data["error"]

    def test_existing_path_scans_normally(self, tool, tmp_path):
        target = tmp_path / "mod.py"
        target.write_text("import os\n\n\ndef f():\n    return 1\n", "utf-8")
        data = _payload(tool(str(tmp_path)))
        assert data["status"] == "ok"
        assert data["total_unused"] >= 1

    def test_clean_project_is_distinguishable(self, tool, tmp_path):
        target = tmp_path / "clean.py"
        target.write_text("def f():\n    return 1\n\n\nf()\n", "utf-8")
        data = _payload(tool(str(tmp_path)))
        assert data["status"] == "ok"
        assert data["total_unused"] == 0


class TestInvalidQuery:
    """R8-16: eine kaputte Query sah aus wie »nichts gefunden«.

    ``code_search op=search pattern="def f([a-z"`` lieferte ``status: ok``,
    ``message: No matches found in directory.`` und ``files_scanned: 0``.
    Ein Agent kann Fehler und leeres Ergebnis nicht unterscheiden und sucht
    weiter, statt die Query zu reparieren.
    """

    @pytest.fixture(scope="class")
    def tool(self):
        from code_intel.tools.search_extractor import code_search_tool

        return code_search_tool

    def test_invalid_tree_sitter_query_falls_back_to_text(self, tool, tmp_path):
        """0.6.152: kaputte Query sucht als Text und meldet den Kompilierfehler im Feld."""
        (tmp_path / "a.py").write_text("alpha = 1\n", "utf-8")
        data = _payload(tool(str(tmp_path), query="def f([a-z", max_results=10))
        assert data["status"] == "ok"
        assert data.get("mode") == "text-fallback"
        assert "tree_sitter_error" in data

    def test_pattern_mode_explains_that_it_is_not_a_regex(self, tool, tmp_path):
        """R8-16 richtig gestellt: `pattern` ist Substring, kein Regex.

        Der Befund lautete »ungueltiges Regex meldet No matches«. Falsch — der
        Aufruf war gueltig, er hat nur nichts gefunden. Was fehlte, war der
        Hinweis, dass hier gar kein Regex ausgewertet wird.
        """
        (tmp_path / "a.py").write_text("alpha = 1\n", "utf-8")
        data = _payload(tool(str(tmp_path), pattern="def f([a-z", max_results=10))
        assert data["status"] == "ok"
        assert data["mode"] == "text-filter"
        assert "not a regular expression" in data["hint"]

    def test_valid_query_without_hits_stays_ok(self, tool, tmp_path):
        (tmp_path / "a.py").write_text("alpha = 1\n", "utf-8")
        data = _payload(
            tool(str(tmp_path), pattern="(class_definition) @cls", max_results=10)
        )
        assert data["status"] == "ok"
        assert data["match_count"] == 0
