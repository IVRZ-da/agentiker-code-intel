"""Runde 55 — R55-04 (repo_map-Cap), R55-05 (Call-Graph-Sprachen), R55-09 (Scan-Cap).

R55-04: die Shrink-Schleife senkte ``budget`` nur um ``over/4``; solange das
Rendering konstant blieb (budget > estimated_tokens), endete sie ueber
``max_output_bytes`` und cap_output schnitt ``map`` auf 81 Zeichen. ``focus``
stand roh im Payload.
R55-05: Sprachen aus ``_EXT_TO_LANG`` ohne Grammatik/Query (C/C++/.antt)
warfen bei jedem Lauf ``CallGraphParseUnavailable`` → ``unparsed`` und
``repo_map call_graph_truncated=true``.
R55-09: der Verzeichnis-Scan brach bei ``max_results`` still ab.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


def _need_tree_sitter() -> None:
    pytest.importorskip("tree_sitter", reason="tree-sitter not installed")


# --- R55-04: repo_map bleibt im Limit, focus wird gedeckelt -----------------


def _docstring_project(root: Path, files: int = 15, funcs: int = 25) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for i in range(files):
        lines = []
        for j in range(funcs):
            lines.append(
                f"def fn_{i}_{j}(arg):\n"
                f'    """docstring {i} {j} with some words to add length and token usage"""\n'
                f"    return helper_{i}_{j}(arg) + {j}\n"
            )
        (root / f"mod_{i:02d}.py").write_text("\n".join(lines), encoding="utf-8")


def test_repo_map_max_tokens_20000_does_not_shred_map(tmp_path: Path):
    _need_tree_sitter()
    from code_intel._limits import MAX_OUTPUT_BYTES
    from code_intel.tools.repo_map import code_repo_map_tool

    proj = tmp_path / "big"
    _docstring_project(proj)
    raw = code_repo_map_tool(str(proj), max_tokens=20000)
    assert len(raw.encode("utf-8")) <= MAX_OUTPUT_BYTES, len(raw.encode("utf-8"))
    data = _json(raw)
    assert data["status"] == "ok", data
    assert len(data.get("map", "")) > 1000, len(data.get("map", ""))
    trunc = data.get("truncated")
    assert not (isinstance(trunc, dict) and trunc.get("strings") == ["map"]), data


def test_repo_map_long_focus_is_capped_and_map_survives(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools.repo_map import code_repo_map_tool

    proj = tmp_path / "small"
    proj.mkdir()
    (proj / "a.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
    data = _json(code_repo_map_tool(str(proj), focus="x" * 9000))
    assert data["status"] == "ok", data
    assert len(data.get("focus") or "") <= 200, len(data.get("focus") or "")
    assert "def alpha" in data.get("map", ""), data.get("map")


# --- R55-05: Sprachen ohne Parser/Query werden uebersprungen ----------------


def test_call_graph_skips_unsupported_languages(tmp_path: Path):
    _need_tree_sitter()
    from code_intel._call_graph import ensure_call_graph
    from code_intel.tools.repo_map import code_repo_map_tool

    proj = tmp_path / "cproj"
    proj.mkdir()
    (proj / "main.c").write_text("int main(){ return helper(); }\n", encoding="utf-8")
    (proj / "main.cpp").write_text("int main(){ return 0; }\n", encoding="utf-8")
    (proj / "x.antt").write_text("const a = 1\n", encoding="utf-8")
    (proj / "ok.py").write_text("def foo():\n    return 1\n", encoding="utf-8")
    stats = ensure_call_graph(proj)
    assert stats.get("unparsed") == 0, stats
    assert "dependencies missing" not in (stats.get("warning") or ""), stats
    assert stats.get("files") == 1, stats
    data = _json(code_repo_map_tool(str(proj)))
    assert data.get("call_graph_truncated") is False, data


# --- R55-09: Scan-Cap wird gemeldet -----------------------------------------


def _many_files_project(root: Path, files: int = 40, funcs: int = 15) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for i in range(files):
        (root / f"f{i:02d}.py").write_text(
            "".join(f"def g{i}_{j}():\n    return {j}\n\n" for j in range(funcs)),
            encoding="utf-8",
        )


def test_symbols_scan_reports_truncation(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools.symbols import code_symbols_tool

    proj = tmp_path / "many"
    _many_files_project(proj)
    data = _json(code_symbols_tool(str(proj), max_results=20, _raw=True))
    assert data.get("scan_truncated") is True, data
    assert data["status"] == "partial", data["status"]
    assert data["file_count"] < 40, data["file_count"]


def test_symbols_scan_unlimited_has_no_truncation(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools.symbols import code_symbols_tool

    proj = tmp_path / "many0"
    _many_files_project(proj)
    data = _json(code_symbols_tool(str(proj), max_results=0, _raw=True))
    assert not data.get("scan_truncated"), data
    assert data["file_count"] == 40, data["file_count"]


def test_symbols_extractor_scan_reports_truncation(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools import symbols_extractor as se

    se._DIR_SYMBOL_CACHE.clear()
    proj = tmp_path / "many2"
    _many_files_project(proj)
    data = _json(se.code_symbols_tool(str(proj), max_results=20, _raw=True))
    assert data.get("scan_truncated") is True, data
    assert data["status"] == "partial", data["status"]
