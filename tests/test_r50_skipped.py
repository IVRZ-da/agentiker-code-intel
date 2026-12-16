"""Runde 50, R49-13 — Sammel-Scans melden übersprungene nicht-reguläre Dateien.

Ein FIFO im Baum wurde still übersprungen: `code_unused_finder`,
`code_duplicates` und `code_search_by_error` lieferten byte-identische
Payloads mit und ohne FIFO. Vorbild ist `workspace_symbols` mit
`files_skipped`/`skipped`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


def _make_fifo(path: Path) -> bool:
    try:
        os.mkfifo(path)
        return True
    except (OSError, AttributeError):
        return False


@pytest.fixture()
def fifo_tree(tmp_path: Path):
    (tmp_path / "a.py").write_text("import os\n\n\ndef f():\n    return 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("def g():\n    return 2\n", encoding="utf-8")
    if not _make_fifo(tmp_path / "weird.py"):
        pytest.skip("kein mkfifo verfuegbar")
    return tmp_path


def test_iter_source_files_collects_skipped(fifo_tree: Path):
    from code_intel._paths import iter_source_files

    skipped: list = []
    files = iter_source_files(fifo_tree, "*.py", skipped=skipped)
    assert len(files) == 2, files
    assert any("weird" in s for s in skipped), skipped


def test_search_by_error_reports_skipped(fifo_tree: Path):
    from code_intel.tools.search_by_error import code_search_by_error_tool

    data = _json(code_search_by_error_tool(path=str(fifo_tree), error="ValueError"))
    assert data.get("files_skipped") == 1, data
    assert data.get("status") == "partial", data
    assert "NICHT vollstaendig" in (data.get("warning") or ""), data


def test_unused_reports_skipped(fifo_tree: Path):
    from code_intel.tools.unused import code_unused_finder_tool

    data = _json(code_unused_finder_tool(path=str(fifo_tree)))
    assert data.get("files_skipped") == 1, data
    assert data.get("skipped") == {"not_regular": 1}, data


def test_duplicates_reports_skipped(fifo_tree: Path):
    from code_intel.tools.duplicates_extractor import code_duplicates_tool

    data = _json(code_duplicates_tool(path=str(fifo_tree)))
    assert data.get("files_skipped") == 1, data


def test_no_fifo_means_no_partial(tmp_path: Path):
    from code_intel.tools.search_by_error import code_search_by_error_tool

    (tmp_path / "a.py").write_text("def f():\n    raise ValueError('x')\n", encoding="utf-8")
    data = _json(code_search_by_error_tool(path=str(tmp_path), error="ValueError"))
    assert "files_skipped" not in data, data
