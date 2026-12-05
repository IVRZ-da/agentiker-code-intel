"""Regressionstests Bughunt-Runde 29 — code_intel 0.6.87.

Jeder Test schlaegt ohne den zugehoerigen Fix fehl (Vakuum-Probe im CHANGELOG).
"""

import json
import time
from pathlib import Path

from code_intel.lsp import heuristics as h
from code_intel.tools import search_extractor


GO_SOURCE = 'package main\nfunc greet(name string) string { return "hi" }\n'


class TestAstFallbackScanBound:
    """R29-06: AST-Fallback darf nicht ab einem Elternbaum scannen."""

    def test_definition_search_uses_file_directory(self, tmp_path, monkeypatch):
        from code_intel import code_tools

        seen = {}
        real = code_tools.code_search_tool

        def spy(**kwargs):
            seen.update(kwargs)
            return real(**kwargs)

        monkeypatch.setattr(code_tools, "code_search_tool", spy)

        f = tmp_path / "sample.go"
        f.write_text(GO_SOURCE)
        result = json.loads(h._ast_fallback_definition(str(f), 1, 5, "go"))

        assert result.get("method") in ("fallback_ast", "fallback")
        assert "path" in seen, "code_search_tool wurde nicht aufgerufen"
        assert Path(seen["path"]).resolve() == tmp_path.resolve()

    def test_definition_in_big_parent_tree_is_fast(self, tmp_path):
        parent = tmp_path / "parent"
        child = parent / "child"
        child.mkdir(parents=True)
        for i in range(200):
            (parent / f"noise{i}.py").write_text("x = 1\n")
        f = child / "sample.go"
        f.write_text(GO_SOURCE)

        started = time.monotonic()
        json.loads(h._ast_fallback_definition(str(f), 1, 5, "go"))
        elapsed = time.monotonic() - started

        assert elapsed < 5.0, f"Fallback brauchte {elapsed:.1f}s"


class TestRenameMessage:
    """R29-05: Fehlschlag nennt den fehlenden Projektkontext als Ursache."""

    def test_rename_msg_mentions_project_context(self, tmp_path, monkeypatch):
        from code_intel.lsp import tools_handler as th

        f = tmp_path / "mod.py"
        f.write_text("def old_name():\n    pass\n")

        class _Bridge:
            def ensure_initialized(self):
                return True

            def rename(self, *args, **kwargs):
                return None

        class _Manager:
            def get_bridge(self, lang, path):
                return _Bridge()

        monkeypatch.setattr(th, "get_lsp_manager", lambda: _Manager())

        out = th.code_rename_tool(str(f), line=1, new_name="x_name", dry_run=True)
        lowered = out.lower()
        assert "workspace" in lowered
        assert "refactor" in lowered


class TestComplexityDirectoryHint:
    """R29-04: Verzeichnis ohne directory=true nennt das Flag."""

    DIR = Path(__file__).resolve().parents[1] / "tools"

    def test_complexity_dir_hint(self):
        from code_intel.tools.complexity import code_complexity_tool

        out = code_complexity_tool(str(self.DIR))
        assert "directory=true" in out
        assert "Could not detect language" not in out


class TestLspDiagnosticsStatus:
    """R29-03: Fehler im Fallback ergibt ``status: error``, nicht ``ok``."""

    DIR = Path(__file__).resolve().parents[1] / "tools"

    def test_diag_status_payload_has_error(self):
        data = json.loads(h._ast_fallback_diagnostics(str(self.DIR), "python"))
        assert "error" in data

    def test_diag_status_error_via_dispatcher(self):
        import code_intel
        from code_intel import namespaces as ns
        from code_intel.lsp_bridge import register_lsp_tools

        catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
        handlers = {s["name"]: s["handler"] for s in ns.build_tool_specs(catalog)}

        data = json.loads(handlers["code_lsp"]({
            "op": "diagnostics", "path": str(self.DIR), "format": "json",
        }))
        assert data.get("status") == "error"


class TestGitOpsRejectDirectory:
    """R29-02: Verzeichnis als ``path`` — klare Meldung statt OSError/Erfolg."""

    DIR = Path(__file__).resolve().parents[1] / "tools"

    def test_git_path_dir_log_symbol(self):
        from code_intel.tools.git import code_git_log_symbol_tool

        out = code_git_log_symbol_tool(str(self.DIR), 3)
        assert "is a directory" in out
        assert "Errno 21" not in out

    def test_git_path_dir_timeline(self):
        from code_intel.tools.timeline import code_timeline_tool

        out = code_timeline_tool(str(self.DIR), 3)
        assert "is a directory" in out


class TestTestsForSymbolContract:
    """R29-01: ``symbol`` wird akzeptiert und aufgeloest (statt nur ``line``)."""

    REPO = Path(__file__).resolve().parents[1]
    TARGET = REPO / "tools" / "test_coverage.py"

    def test_symbol_contract_resolves_without_line(self):
        from code_intel.tools.test_coverage import code_tests_for_symbol_tool

        data = json.loads(code_tests_for_symbol_tool(
            str(self.TARGET), symbol="code_tests_for_symbol_tool", _raw=True))
        assert data.get("symbol") == "code_tests_for_symbol_tool"
        assert data.get("total_tests_found", 0) >= 1

    def test_symbol_contract_handler_forwards_symbol(self):
        from code_intel.tools.test_coverage import _handle_code_tests_for_symbol

        data = json.loads(_handle_code_tests_for_symbol({
            "path": str(self.TARGET),
            "symbol": "code_tests_for_symbol_tool",
            "_raw": True,
        }))
        assert data.get("symbol") == "code_tests_for_symbol_tool"
        assert data.get("error") is None


class TestDirectoryScanBudget:
    """R29-06: der Verzeichnis-Scan laeuft mit hartem Budget."""

    def test_directory_search_passes_budget_to_walk(self, tmp_path, monkeypatch):
        calls = {}

        def fake_walk(root, suffixes=(), *, max_files=5000,
                      max_depth=4, time_budget_s=0.15, stats=None):
            calls.update({
                "root": root, "max_files": max_files,
                "max_depth": max_depth, "time_budget_s": time_budget_s,
                "stats": stats,
            })
            return iter(())

        monkeypatch.setattr(search_extractor, "walk_files", fake_walk)

        out = json.loads(search_extractor._code_search_directory(
            tmp_path, query="(function_definition) @f"))
        assert calls["max_files"] == search_extractor._DIR_SCAN_MAX_FILES
        assert calls["time_budget_s"] == search_extractor._DIR_SCAN_TIME_S
        assert out["scan_budget"]["max_files"] == search_extractor._DIR_SCAN_MAX_FILES
        assert "scan_truncated" in out
