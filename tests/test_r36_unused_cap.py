"""R36-01: unused_finder darf einen erreichten max_files-Deckel nicht verschweigen.

Vorher: `_find_unused_imports` gab nur eine Liste zurueck, der Deckel landete als
`logger.warning` im Log. Der Aufrufer leitete `limit_reached` aus den *Eintraegen*
ab (`references_complete is False`) — bei null Treffern ist die Liste leer, also
`limit_reached: false`. Antwort: "clean", obwohl 40 von 334 Dateien geprueft waren.
"""
from __future__ import annotations

import json

import pytest

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path

CLEAN = "def alpha():\n    return 1\n\n\ndef beta():\n    return alpha()\n"


@pytest.fixture()
def project(tmp_path):
    for i in range(6):
        (tmp_path / f"m{i}.py").write_text(CLEAN)
    return tmp_path


def _payload(result):
    return json.loads(result)


class TestImportCap:
    def test_capped_scan_is_partial_and_counted(self, project):
        from code_intel.tools.unused import code_unused_finder_tool

        data = _payload(code_unused_finder_tool(str(project), kinds=["imports"], max_files=2))
        assert data["limit_reached"] is True, data
        assert data["status"] == "partial", data
        assert data["files_scanned"] == 2, data
        assert "2 Dateien" in data["warning"], data["warning"]

    def test_cap_with_zero_findings_is_not_reported_as_clean(self, project):
        """Der eigentliche Befund: leeres Ergebnis + Deckel war "clean"."""
        from code_intel.tools.unused import code_unused_finder_tool

        data = _payload(code_unused_finder_tool(str(project), kinds=["imports"], max_files=1))
        assert data["total_unused"] == 0
        assert data["status"] == "partial", "0 Treffer bei erreichtem Deckel ist nicht 'sauber'"
        assert data["limit_reached"] is True

    def test_unlimited_scan_stays_ok(self, project):
        from code_intel.tools.unused import code_unused_finder_tool

        data = _payload(code_unused_finder_tool(str(project), kinds=["imports"], max_files=0))
        assert data["status"] == "ok", data
        assert data.get("limit_reached") is not True, "ohne Deckel kein limit_reached"
        assert data["files_scanned"] == 6, data

    def test_scanner_returns_status_tuple(self, project):
        from code_intel.tools.unused import _find_unused_imports_scan

        # R42-P3-04: das Tupel traegt seit 0.6.112 auch den Timeout-Zustand.
        results, capped, scanned, timed_out = _find_unused_imports_scan(
            str(project), max_files=3
        )
        assert isinstance(results, list)
        assert capped is True
        assert scanned == 3
        assert timed_out is False

    def test_legacy_wrapper_still_returns_a_list(self, project):
        from code_intel.tools.unused import _find_unused_imports

        out = _find_unused_imports(str(project), max_files=2)
        assert isinstance(out, list), "Wrapper muss weiter eine Liste liefern"


class TestActuallyUnusedDetection:
    def test_unused_import_is_found_without_cap(self, tmp_path):
        from code_intel.tools.unused import code_unused_finder_tool

        (tmp_path / "a.py").write_text("import json\n\n\ndef x():\n    return 1\n")
        data = _payload(code_unused_finder_tool(str(tmp_path), kinds=["imports"], max_files=0))
        assert data["total_unused"] >= 1, data
        assert data["status"] == "ok"
