"""Tests für das Shared Pattern Repository (scout/shared/patterns.py).

MIGRIERT AUS: scout/tests/test_e2e/test_e2e_patterns.py
Grund: war als E2E-Test markiert (E2E_TEST=1) obwohl reine Unit-Tests.
Enthält CRUD-Tests für save_pattern, get_pattern, delete_pattern
(die frueheren Research-Patterns sind mit der research-Domain entfallen).
"""


# ---------------------------------------------------------------------------
# shared.patterns CRUD
# ---------------------------------------------------------------------------


class TestSharedPatterns:
    """Save, Get, Delete auf shared.patterns."""

    def test_pattern_save_and_retrieve(self):
        """Pattern speichern und via get_pattern/delete_pattern abrufen/löschen."""
        from code_intel.bughunt._compat.patterns import delete_pattern, get_pattern, save_pattern

        pid = save_pattern({
            "name": "Test Pattern",
            "description": "Created during unit test",
            "category": "code-quality",
            "severity": "P2",
            "scan_type": "grep",
            "scan_query": "test.*pattern",
            "scan_file_glob": "**/*.py",
            "scan_language": "python",
        })
        assert pid is not None

        retrieved = get_pattern(pid)
        assert retrieved is not None
        assert retrieved.get("name") == "Test Pattern"

        delete_pattern(pid)
        assert get_pattern(pid) is None

    def test_get_patterns_for_analysis_returns_list(self):
        """get_patterns_for_analysis gibt Liste zurück (kann leer sein)."""
        from code_intel.bughunt._compat.patterns import get_patterns_for_analysis
        patterns = get_patterns_for_analysis()
        assert isinstance(patterns, list)

    def test_delete_nonexistent_pattern(self):
        """Löschen eines nicht-existierenden Patterns verursacht keinen Fehler."""
        from code_intel.bughunt._compat.patterns import delete_pattern
        # Sollte keinen Fehler werfen
        delete_pattern("nonexistent_pattern_id_xyz")


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
