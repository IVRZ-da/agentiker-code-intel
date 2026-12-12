"""Regressionstests Runde 46, Welle 8 — R45-C-08.

- C-08: ``hot_paths depth=0`` liess den Scan still auf die Wurzel schrumpfen
  (``total_edges`` fiel auf einen Bruchteil), ``status: ok`` ohne Hinweis.
"""

from __future__ import annotations

import json
from pathlib import Path


def _payload(out):
    return json.loads(out) if isinstance(out, str) else out


def test_hot_paths_rejects_depth_zero(tmp_path: Path):
    from code_intel.tools.graph_analysis import code_hot_paths_tool

    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "b.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "a.py").write_text("import pkg.b\n", encoding="utf-8")
    data = _payload(code_hot_paths_tool(path=str(tmp_path), top_n=5, depth=0))
    assert data["status"] == "error", data
    assert "depth" in json.dumps(data, ensure_ascii=False).lower(), data


def test_hot_paths_depth_one_still_works(tmp_path: Path):
    from code_intel.tools.graph_analysis import code_hot_paths_tool

    (tmp_path / "a.py").write_text("import b\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("x = 1\n", encoding="utf-8")
    data = _payload(code_hot_paths_tool(path=str(tmp_path), top_n=5, depth=1))
    assert data.get("status") != "error", data
