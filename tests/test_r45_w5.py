"""Regressionstests Runde 45, Welle 5 — R45-B-04 und R45-C-10.

- R45-B-04: das blame-Fenster lief ueber das Dateiende hinaus; `context_end`
  nannte eine Zeile, die es nicht gibt.
- R45-C-10: `path=""` wurde von `Path("").resolve()` still zum Arbeitsverzeichnis
  und lieferte bis zu 147 Dateien fuer einen Aufruf ohne Ziel.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


def _call(group: str, **kwargs):
    import code_intel as ci
    import code_intel.namespaces as ns

    catalog = ns.build_catalog(ci._register_ast_tools, ci._register_lsp_and_cache)
    out = catalog[group]["handler"](kwargs)
    return json.loads(out) if isinstance(out, str) else out


def test_blame_window_stays_inside_file():
    from code_intel.tools.blame import code_git_blame_tool

    target = Path(__file__).resolve().parents[1] / "tools" / "pattern.py"
    payload = code_git_blame_tool(path=str(target), line=100000, limit=4)
    data = json.loads(payload) if isinstance(payload, str) else payload
    if data.get("status") not in ("ok", "partial"):
        pytest.skip(f"keine git-Historie: {data.get('status')}")
    file_lines = data.get("file_lines")
    assert file_lines, data
    assert data.get("context_end", 0) <= file_lines, data
    assert data.get("line_used") == file_lines


def test_empty_path_is_rejected():
    # Pflichtfeld: der required-Check faengt es ab — entscheidend ist, dass es
    # kein CWD-Scan wird.
    data = _call("code_search", op="overview", path="")
    assert data.get("status") == "error", data
    assert "path" in json.dumps(data).lower()


def test_whitespace_path_is_rejected():
    # "   " passiert den required-Check (nicht leer) — hier greift die zentrale
    # Pruefung, sonst waere es ein CWD-Scan.
    data = _call("code_search", op="overview", path="   ")
    assert data.get("status") == "error", data
    assert "kein Ziel" in json.dumps(data, ensure_ascii=False), data
