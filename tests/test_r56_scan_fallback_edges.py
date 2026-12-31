"""R56-12/13/14/17: Scan-Kappung und Textsuch-Fallback — Randfaelle.

- R56-12: ``code_symbols`` meldete ``scan_truncated``/``partial``, wenn
  ``max_results`` exakt erreicht war (nichts fehlte).
- R56-13: Textsuch-Fallback unterdrueckt, sobald ``.c``/``.h`` im Ordner lag.
- R56-14: ``files_scanned`` zaehlte nur Dateien mit Treffern.
- R56-17: Textsuch-Fallback meldete ``truncated=true`` bei exakt ``max_results``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


class _Ctx:
    def __init__(self):
        self.tools: dict[str, dict] = {}

    def register_tool(self, name=None, **kw):
        self.tools[name] = kw


@pytest.fixture(scope="module")
def legacy():
    import code_intel

    ctx = _Ctx()
    code_intel._register_ast_tools(ctx)
    return {name: tool["handler"] for name, tool in ctx.tools.items()}


def _json(out) -> dict:
    if isinstance(out, dict):
        return out
    return json.loads(out)


def _five_funcs(d: Path, n: int = 2):
    for i in range(n):
        (d / f"m{i}.py").write_text(
            "".join(f"def f{i}_{j}():\n    return {j}\n\n" for j in range(5)),
            encoding="utf-8",
        )


def test_symbols_exact_limit_not_truncated(legacy, tmp_path):
    _five_funcs(tmp_path)
    exact = _json(legacy["code_symbols"]({"path": str(tmp_path), "max_results": 10, "fmt": "json"}))
    assert exact.get("status") == "ok", exact.get("status")
    assert not exact.get("scan_truncated"), exact.get("truncated")
    assert exact["total_symbols"] == 10

    below = _json(legacy["code_symbols"]({"path": str(tmp_path), "max_results": 9, "fmt": "json"}))
    assert below.get("status") == "partial"
    assert below.get("scan_truncated") is True

    above = _json(legacy["code_symbols"]({"path": str(tmp_path), "max_results": 11, "fmt": "json"}))
    assert above.get("status") == "ok"
    assert not above.get("scan_truncated")


def test_code_search_files_scanned_counts_no_match_files(legacy, tmp_path):
    _five_funcs(tmp_path)
    data = _json(legacy["code_search"]({
        "path": str(tmp_path), "pattern": "zzzz_no_match", "fmt": "json",
    }))
    assert data.get("match_count", 0) == 0
    assert data.get("files_scanned") == 2, data.get("files_scanned")


def test_c_only_directory_falls_back_to_text(legacy, tmp_path):
    (tmp_path / "main.c").write_text("int foobar = 1;\n", encoding="utf-8")
    data = _json(legacy["code_search"]({
        "path": str(tmp_path), "pattern": "foobar", "fmt": "json",
    }))
    assert data.get("match_count", 0) >= 1, data
    assert any(r.get("file", "").endswith("main.c") for r in data.get("results") or [])


def test_md_plus_c_directory_still_searches_md(legacy, tmp_path):
    (tmp_path / "README.md").write_text("foobar docs\n", encoding="utf-8")
    (tmp_path / "main.c").write_text("int foobar = 1;\n", encoding="utf-8")
    data = _json(legacy["code_search"]({
        "path": str(tmp_path), "pattern": "foobar", "fmt": "json",
    }))
    assert data.get("match_count", 0) >= 1, data
    files = {Path(r["file"]).name for r in data.get("results") or []}
    assert "README.md" in files, files


def test_text_fallback_exact_limit_not_truncated(legacy, tmp_path):
    (tmp_path / "note.md").write_text("foobar only match\n", encoding="utf-8")
    one = _json(legacy["code_search"]({
        "path": str(tmp_path), "pattern": "foobar", "max_results": 1, "fmt": "json",
    }))
    assert one.get("match_count") == 1, one
    assert not one.get("truncated"), one

    (tmp_path / "note.md").write_text("foobar first\nfoobar second\n", encoding="utf-8")
    two = _json(legacy["code_search"]({
        "path": str(tmp_path), "pattern": "foobar", "max_results": 1, "fmt": "json",
    }))
    assert two.get("match_count") == 1
    assert two.get("truncated") is True, two
