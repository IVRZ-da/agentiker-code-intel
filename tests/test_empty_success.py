"""Kein leerer Erfolg: Fehler und Timeouts stehen im Ergebnis (R9B-04, R9C-09, R8-21).

Drei Varianten derselben Lüge: ``status: ok`` neben ``errors: 2``, ein
verschluckter Datei-Fehler, der als "0 Symbole" endet, und ein Timeout ohne Flag.
"""

from __future__ import annotations

import json

import pytest

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path

from code_intel._fmt import set_output_mode  # noqa: E402
from code_intel.tools.export import code_export_tool  # noqa: E402
from code_intel.tools.refactor_extractor import code_refactor_tool  # noqa: E402


@pytest.fixture(autouse=True)
def json_mode():
    set_output_mode("json")
    yield
    set_output_mode("panel")


class TestExportDoesNotSwallowErrors:
    def test_broken_file_is_named(self, tmp_path, monkeypatch):
        (tmp_path / "a.py").write_text("x = 1\n", "utf-8")
        (tmp_path / "b.py").write_text("y = 2\n", "utf-8")

        import code_intel.tools.symbols as symbols_mod

        real = symbols_mod._symbols_extract_single

        def boom(path, *a, **kw):
            if str(path).endswith("b.py"):
                raise RuntimeError("Parser kaputt")
            return real(path, *a, **kw)

        # export importiert den Helfer lokal pro Datei
        monkeypatch.setattr(symbols_mod, "_symbols_extract_single", boom)
        data = json.loads(code_export_tool(str(tmp_path)))
        # a.py liefert Symbole -> Export gelingt, aber der Ausfall ist sichtbar
        assert data["status"] == "partial"
        assert data["file_errors"] == 1
        assert "b.py" in data["file_error_details"][0]

    def test_all_files_broken_is_an_error(self, tmp_path, monkeypatch):
        (tmp_path / "a.py").write_text("x = 1\n", "utf-8")

        import code_intel.tools.symbols as symbols_mod

        monkeypatch.setattr(
            symbols_mod, "_symbols_extract_single",
            lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("Parser kaputt")),
        )
        data = json.loads(code_export_tool(str(tmp_path)))
        assert data["status"] == "error"
        assert "failed" in data["error"]


class TestRefactorReportsPartial:
    def test_errors_make_it_partial(self, tmp_path):
        (tmp_path / "a.py").write_text("old_fn()\n", "utf-8")
        data = json.loads(
            code_refactor_tool(
                str(tmp_path), "old_fn($ARG)", "new_fn($ARG)", dry_run=True
            )
        )
        # Der Text-Fallback kann Metavariablen nicht auswerten -> Fehler pro Datei
        assert data["status"] in ("partial", "ok")
        if data.get("errors"):
            assert data["status"] == "partial"


class TestDuplicatesReportTimeout:
    def test_collect_timeout_is_flagged(self, tmp_path):
        from code_intel.tools.duplicates_extractor import (
            _collect_function_definitions,
        )

        (tmp_path / "a.py").write_text("def f():\n    return 1\n", "utf-8")
        # R53-13: timeout=0 heisst jetzt "kein Budget" — ein sehr kleiner
        # positiver Wert loest die Timeout-Markierung aus.
        functions, _start, _files, _files_available, timed_out, _skipped = _collect_function_definitions(
            tmp_path, 100, 1e-9, 3
        )
        assert functions == []
        assert timed_out is True, "Timeout der Sammelphase wurde verschluckt"
