"""Runde 51 — R50-01/R49-13-Rest: `export` meldet übersprungene nicht-reguläre
Dateien.

Der Scan lief vorher je Endung (`for ext in _EXT_TO_LANG: rglob(f"*{ext}")`).
Ein FIFO hat keine Endung und war damit nie Kandidat — die Antwort sah
vollständig aus, obwohl ein Eintrag des Baums unanalysiert blieb.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


@pytest.fixture()
def fifo_tree(tmp_path: Path):
    (tmp_path / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("class B:\n    pass\n", encoding="utf-8")
    try:
        os.mkfifo(tmp_path / "pipe.py")
    except (OSError, AttributeError):
        pytest.skip("kein mkfifo verfuegbar")
    return tmp_path


def test_export_reports_skipped(fifo_tree: Path):
    from code_intel.tools.export import code_export_tool

    data = _json(code_export_tool(path=str(fifo_tree)))
    assert data.get("files_skipped") == 1, data
    assert data.get("skipped") == {"not_regular": 1}, data
    assert data.get("status") == "partial", data
    assert data.get("total_symbols", 0) >= 2, data


def test_export_without_fifo_is_clean(tmp_path: Path):
    from code_intel.tools.export import code_export_tool

    (tmp_path / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    data = _json(code_export_tool(path=str(tmp_path)))
    assert "files_skipped" not in data, data


def test_export_scans_each_file_once(tmp_path: Path):
    """Die eine Traversierung darf keine Datei doppelt zählen."""
    from code_intel.tools.export import code_export_tool

    (tmp_path / "only.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    data = _json(code_export_tool(path=str(tmp_path)))
    assert data.get("total_files") == 1, data
    assert data.get("total_symbols") == 1, data
