"""Runde 50, R49-06 — der CLI-Schreibpfad `_ast_grep_apply` wurde von der
r44-Suite nie gefahren (0 von 70 Testfunktionen mit abweichenden Markern).

Dieser Test fährt den Produktivzweig: ast-grep-CLI vorhanden, ``dry_run=False``.
Fehlt die CLI, wird übersprungen — aber dann ist auch der Pfad im Betrieb weg.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


@pytest.fixture()
def cli_available():
    from code_intel.tools import batch as batch_mod

    finder = getattr(batch_mod, "_find_ast_grep", None)
    if finder is None:
        pytest.skip("kein _find_ast_grep im Modul")
    if finder() is None:
        pytest.skip("ast-grep CLI nicht installiert")
    return True


def test_ast_grep_apply_writes_via_cli(tmp_path: Path, cli_available):
    """Der Standardweg im Betrieb: CLI vorhanden, Schreiben aktiv."""
    from code_intel.tools.batch import code_batch_refactor_tool

    target = tmp_path / "a.py"
    target.write_text("def f():\n    return 1\n\n\ndef g():\n    return 1\n", encoding="utf-8")

    out = code_batch_refactor_tool(
        path=str(tmp_path), pattern="return 1", rewrite="return 42", dry_run=False
    )
    data = _json(out)

    assert data.get("used_ast_grep") is True, data
    assert data.get("status") in ("ok", "partial"), data
    written = target.read_text(encoding="utf-8")
    assert written.count("return 42") == 2, written
    assert data.get("files_changed", 0) >= 1, data


def test_ast_grep_dry_run_previews_via_cli(tmp_path: Path, cli_available):
    """Gegenprobe: derselbe Pfad ohne Schreiben."""
    from code_intel.tools.batch import code_batch_refactor_tool

    target = tmp_path / "a.py"
    target.write_text("def f():\n    return 1\n", encoding="utf-8")

    out = code_batch_refactor_tool(
        path=str(tmp_path), pattern="return 1", rewrite="return 42", dry_run=True
    )
    data = _json(out)

    assert data.get("used_ast_grep") is True, data
    assert target.read_text(encoding="utf-8").count("return 1") == 1
