"""R36-02: Subtypes-Scan darf seinen Abbruch nicht verschweigen.

Vorher: `_scan_subtypes_in_project` brach bei 2.000 Dateien / 2 s mit
`return result` ab; der Payload sagte nichts. Ein leeres `(none)` war damit nicht
von "diese Klasse hat keine Subtypen" zu unterscheiden — dieselbe Klasse wie R35-06.
"""
from __future__ import annotations


from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path

FILES = 8


def _parser_and_query():
    """Parser + Extends-Query wie in _ast_type_hierarchy_subtypes."""
    from tree_sitter import Query

    from code_intel.code_tools import _get_language, _get_parser

    return _get_parser("python"), Query(_get_language("python"), th_query())


def th_query():
    from code_intel.tools.type_hierarchy import _PYTHON_CLASS_EXTENDS

    return _PYTHON_CLASS_EXTENDS


def _make_project(tmp_path):
    (tmp_path / "parent.py").write_text("class Parent:\n    pass\n")
    for i in range(FILES):
        (tmp_path / f"c{i}.py").write_text(f"from parent import Parent\n\n\nclass Child{i}(Parent):\n    pass\n")
    return tmp_path


class TestSubtypeScanStats:
    def test_cap_fills_stats(self, tmp_path, monkeypatch):
        from code_intel.tools import type_hierarchy as th

        project = _make_project(tmp_path)
        monkeypatch.setattr(th, "_SUBTYPE_SCAN_MAX_FILES", 2)

        parser, query = _parser_and_query()
        stats: dict = {}
        out = th._scan_subtypes_in_project(
            "Parent", project, parser, query, "python", stats=stats
        )
        assert isinstance(out, list)
        assert stats.get("limit_reached") is True, stats
        assert stats.get("files_scanned") == 2, stats
        assert stats.get("max_files") == 2

    def test_no_cap_leaves_stats_empty(self, tmp_path):
        from code_intel.tools import type_hierarchy as th

        project = _make_project(tmp_path)
        parser, query = _parser_and_query()
        stats: dict = {}
        th._scan_subtypes_in_project("Parent", project, parser, query, "python", stats=stats)
        assert stats.get("limit_reached") is not True, stats

    def test_call_without_stats_still_works(self, tmp_path):
        """18 Alt-Tests rufen die Funktion ohne stats auf und erwarten eine Liste."""
        from code_intel.tools import type_hierarchy as th

        project = _make_project(tmp_path)
        parser, query = _parser_and_query()
        assert isinstance(th._scan_subtypes_in_project("Parent", project, parser, query, "python"), list)


class TestSubtypeWarningInPayload:
    """Die Meldung selbst ist testbar, unabhaengig von Parser- und LSP-Caches."""

    def test_warning_names_count_and_budget(self):
        from code_intel.lsp.tools_core import subtype_cap_warning

        text = subtype_cap_warning(
            {"limit_reached": True, "files_scanned": 2000, "elapsed_s": 2.01,
             "max_files": 2000, "time_budget_s": 2.0}
        )
        assert text and "2000 Dateien" in text
        assert "NICHT belegt" in text

    def test_no_cap_no_warning(self):
        from code_intel.lsp.tools_core import subtype_cap_warning

        assert subtype_cap_warning({}) is None
        assert subtype_cap_warning(None) is None

    def test_handler_uses_the_warning(self):
        """Der Handler darf die Meldung nicht wieder nur ins Log schreiben."""
        import inspect

        from code_intel.lsp import tools_core

        src = inspect.getsource(tools_core.code_type_hierarchy_tool)
        assert "subtype_cap_warning(" in src
        assert "stats=subs_stats" in src
