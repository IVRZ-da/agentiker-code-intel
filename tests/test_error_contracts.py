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
