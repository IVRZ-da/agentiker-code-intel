"""Regressionstests Runde 46, Welle 9 — R45-C-07 und R45-C-09.

- C-07: `line`-Obergrenze fehlte bei `code_graph op=callers` und `impact` —
  `line=1e9` lieferte `status: ok` mit leerer Liste.
- C-09: `code_overview` auf einem Verzeichnis meldete `count: 7` bei acht
  Dateien, `status: ok` und keinen Hinweis auf die fehlgeschlagene Datei.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest


def _catalog():
    import code_intel as ci
    import code_intel.namespaces as ns

    return ns.build_catalog(ci._register_ast_tools, ci._register_lsp_and_cache)


def _payload(out):
    return json.loads(out) if isinstance(out, str) else out


def test_callers_rejects_line_behind_eof(tmp_path: Path):
    target = tmp_path / "alpha.py"
    target.write_text("def a():\n    return 1\n", encoding="utf-8")
    out = _catalog()["code_graph"]["handler"](
        {"op": "callers", "path": str(target), "line": 1000000000}
    )
    data = _payload(out)
    assert data["status"] == "error", data
    assert "outside" in json.dumps(data), data


def test_callers_accepts_valid_line(tmp_path: Path):
    target = tmp_path / "beta.py"
    target.write_text("def a():\n    return 1\n", encoding="utf-8")
    out = _catalog()["code_graph"]["handler"](
        {"op": "callers", "path": str(target), "line": 1}
    )
    data = _payload(out)
    assert data.get("status") != "error", data


def test_overview_counts_all_files_and_flags_partial(tmp_path: Path):
    (tmp_path / "ok_a.py").write_text("def a():\n    return 1\n", encoding="utf-8")
    bad = tmp_path / "bad_b.py"
    bad.write_text("def b():\n    return 2\n", encoding="utf-8")
    bad.chmod(0o000)
    try:
        out = _catalog()["code_search"]["handler"](
            {"op": "overview", "path": str(tmp_path)}
        )
        data = _payload(out)
    finally:
        bad.chmod(0o644)
    if os.geteuid() == 0:
        pytest.skip("root ignoriert chmod 000")
    assert data["count"] == len(data["files"]), data
    assert data["status"] == "partial", data
    assert data["failed_count"] >= 1, data
    assert data["errors"], data
