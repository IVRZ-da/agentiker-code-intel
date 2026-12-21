"""Scanrunner: Antwort-Parsing und Fehlerpfade.

``_get_result_text`` muss drei MCP-Antwortformate verstehen (verschachtelt,
flach, roh) — geht eines kaputt, verliert der Scan still seine Findings.
Die grep-Fehlerpfade muessen degradieren statt zu werfen.
"""
from __future__ import annotations

import sys

from code_intel.bughunt.bughunt_scanrunner import (
    _get_result_text,
    is_mcp_devtools_available,
    run_grep_scan,
)


class TestGetResultText:
    def test_non_dict_returns_empty(self):
        assert _get_result_text("kein dict") == ""
        assert _get_result_text(None) == ""
        assert _get_result_text([1, 2]) == ""

    def test_mcp_content_list(self):
        result = {"result": {"content": [{"text": "a"}, {"text": "b"}, {"other": 1}]}}
        assert _get_result_text(result) == "a\nb"

    def test_mcp_content_empty_texts_are_dropped(self):
        result = {"result": {"content": [{"text": ""}, {"text": "echt"}]}}
        assert _get_result_text(result) == "echt"

    def test_flat_text(self):
        assert _get_result_text({"result": {"text": "direkt"}}) == "direkt"

    def test_raw_string_result(self):
        assert _get_result_text({"result": "roh"}) == "roh"

    def test_top_level_content(self):
        assert _get_result_text({"content": [{"text": "top"}]}) == "top"

    def test_unknown_shape_returns_empty(self):
        assert _get_result_text({"irgendwas": 1}) == ""


class TestGrepScanDelegates:
    """C15: run_grep_scan ist ein Duennblech ueber die gemeinsame Engine.

    Die Fehlerpfade (Timeout, fehlendes grep, rc=2) liegen in
    ``shared.grep_batch`` und sind in ``tests/test_grep_batch.py`` geprueft —
    die Kopie hier hatte eigene (BRE, --include aus dem Pfadanteil, kein -H).
    """

    def test_delegates_to_grep_batch(self, monkeypatch, tmp_path):
        (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
        import code_intel.bughunt._compat.grep_batch as gb

        seen = {}

        def fake_batch(patterns, root, **kwargs):
            seen["patterns"] = patterns
            seen["root"] = root
            return {"_legacy": [{"file": "a.py", "line": 1, "match": "x"}]}

        monkeypatch.setattr(gb, "grep_batch", fake_batch)
        out = run_grep_scan("x", "*.py", str(tmp_path))

        assert out == [{"file": "a.py", "line": 1, "match": "x"}]
        assert seen["root"] == str(tmp_path)
        # Seit 0.6.20 wird der Glob unveraendert durchgereicht: die rekursive
        # Semantik eines Musters ohne Slash lebt in der Engine (eine Regel).
        assert seen["patterns"][0]["scan_file_glob"] == "*.py"

    def test_glob_with_a_path_is_kept_as_is(self, monkeypatch, tmp_path):
        import code_intel.bughunt._compat.grep_batch as gb

        seen = {}
        monkeypatch.setattr(gb, "grep_batch",
                            lambda patterns, root, **kw: seen.setdefault(
                                "glob", patterns[0]["scan_file_glob"]) and {} or {})
        run_grep_scan("x", "src/**/*.ts", str(tmp_path))
        assert seen["glob"] == "src/**/*.ts"


class TestMcpAvailability:
    def test_false_when_registry_unimportable(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "code_intel.bughunt._compat.registry", None)
        assert is_mcp_devtools_available() is False

    def test_false_when_registry_has_no_attribute(self, monkeypatch):
        import types

        fake = types.ModuleType("code_intel.bughunt._compat.registry")
        monkeypatch.setitem(sys.modules, "code_intel.bughunt._compat.registry", fake)
        assert is_mcp_devtools_available() is False

    def test_true_when_entry_exists(self, monkeypatch):
        import types

        class Registry:
            def get_entry(self, name):
                return object()

        fake = types.ModuleType("code_intel.bughunt._compat.registry")
        fake.registry = Registry()
        monkeypatch.setitem(sys.modules, "code_intel.bughunt._compat.registry", fake)
        assert is_mcp_devtools_available() is True

    def test_false_when_entry_missing(self, monkeypatch):
        import types

        class Registry:
            def get_entry(self, name):
                return None

        fake = types.ModuleType("code_intel.bughunt._compat.registry")
        fake.registry = Registry()
        monkeypatch.setitem(sys.modules, "code_intel.bughunt._compat.registry", fake)
        assert is_mcp_devtools_available() is False
