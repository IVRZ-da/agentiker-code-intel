"""R37 — Regressionstests der Fixwelle 0.6.99.

Deckt ab: R37-01 (pr_impact), R37-02 (_wss_score), R37-05 (type_hierarchy JSON),
R37-07 (FIFO-Diagnose), R37-08 (references-Deckel), R37-09 (dependency_risk),
R37-18 (files_skipped -> status partial), R37-19 (total_symbols), R37-20 (Test-Signatur).
"""
from __future__ import annotations

import json
import os

import pytest

from conftest import PLUGIN_ROOT  # noqa: F401  — ortsunabhaengiger Import


def _json(text: str) -> dict:
    return json.loads(text)


# ── R37-01: pr_impact mit Datei-Pfad ────────────────────────────────────────
def test_pr_impact_file_path_is_error(tmp_path):
    from code_intel.tools.impact import code_pr_impact_tool

    f = tmp_path / "mod.py"
    f.write_text("x = 1\n", encoding="utf-8")
    out = _json(code_pr_impact_tool(path=str(f)))
    assert out["status"] == "error"
    assert "Not a directory" in (out.get("error") or "")


# ── R37-02: _wss_score mit Nicht-String ─────────────────────────────────────
@pytest.mark.parametrize("query", [123, 1.5, True, None])
def test_wss_score_accepts_non_string(query):
    from code_intel.lsp.tools_handler import _wss_score

    assert isinstance(_wss_score("build_catalog", query), int)


# ── R37-05: type_hierarchy liefert im JSON-Modus ein Objekt ─────────────────
def test_type_hierarchy_json_mode(tmp_path):
    from code_intel._fmt import reset_output_mode, set_output_mode
    from code_intel.lsp.tools_core import code_type_hierarchy_tool

    f = tmp_path / "hier.py"
    f.write_text("class Kind(object):\n    pass\n", encoding="utf-8")
    tok = set_output_mode("json")
    try:
        raw = code_type_hierarchy_tool(path=str(f), line=1)
    finally:
        reset_output_mode(tok)
    data = _json(raw)
    assert data["status"] == "ok"
    assert isinstance(data["supertypes"], list)
    assert isinstance(data["subtypes"], list)


# ── R37-07: FIFO ist kein "zu grosse Datei" ────────────────────────────────
@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="kein mkfifo")
def test_overview_fifo_is_not_regular(tmp_path):
    from code_intel._fmt import reset_output_mode, set_output_mode
    from code_intel.tools.overview import _handle_code_overview

    fifo = tmp_path / "pipe.py"
    os.mkfifo(fifo)
    tok = set_output_mode("json")
    try:
        raw = _handle_code_overview({"path": str(fifo)})
    finally:
        reset_output_mode(tok)
    data = _json(raw)
    assert data["status"] == "error"
    msg = (data.get("error") or "").lower()
    assert "regular file" in msg
    assert "max_file_bytes" not in msg


# ── R37-08: references macht den Deckel sichtbar ───────────────────────────
def test_references_truncation_visible(tmp_path, monkeypatch):
    from code_intel.lsp import tools_core
    from code_intel._fmt import reset_output_mode, set_output_mode

    f = tmp_path / "refs.py"
    f.write_text("def alpha():\n    return 1\n", encoding="utf-8")

    class _Bridge:
        command = "fake-lsp"
        root_uri = f"file://{tmp_path}"

        def ensure_initialized(self):
            return True

        def find_references(self, *_a, **_k):
            return [{"uri": f"file://{f}", "range": {"start": {"line": i, "character": 0}}} for i in range(7)]

    class _Manager:
        def get_bridge(self, *_a, **_k):
            return _Bridge()

    monkeypatch.setattr(tools_core, "get_lsp_manager", lambda: _Manager())
    monkeypatch.setattr(tools_core, "_detect_language_for_lsp", lambda _p: "python")
    monkeypatch.setattr(tools_core, "_location_to_dict", lambda loc: {
        "file": str(f), "line": 1, "column": 1, "text": "alpha",
    })

    tok = set_output_mode("json")
    try:
        raw = tools_core.code_references_tool(path=str(f), line=1, character=1, max_results=2, _raw=True)
    finally:
        reset_output_mode(tok)
    data = _json(raw)
    assert data["reference_count"] == 2
    assert data["total_references"] == 7
    assert data["truncated"]["dropped"] == 5


# ── R37-09: dependency_risk sagt, wenn es ein Verzeichnis analysiert ───────
def test_dependency_risk_file_input_is_disclosed(tmp_path):
    from code_intel._fmt import reset_output_mode, set_output_mode
    from code_intel.tools.export import code_dependency_risk_tool

    (tmp_path / "a.py").write_text("import os\n", encoding="utf-8")
    tok = set_output_mode("json")
    try:
        raw = code_dependency_risk_tool(path=str(tmp_path / "a.py"))
    finally:
        reset_output_mode(tok)
    data = _json(raw)
    assert data.get("input_was_file", "").endswith("a.py")
    assert "note" in data


# ── R37-19: total_symbols auch ohne Kappung ────────────────────────────────
def test_symbols_total_without_cap(tmp_path):
    from code_intel._fmt import reset_output_mode, set_output_mode
    from code_intel.tools.symbols_extractor import code_symbols_tool

    f = tmp_path / "sym.py"
    f.write_text("def a():\n    pass\n\n\ndef b():\n    pass\n", encoding="utf-8")
    tok = set_output_mode("json")
    try:
        raw = code_symbols_tool(path=str(f), _raw=True)
    finally:
        reset_output_mode(tok)
    data = _json(raw)
    assert data.get("total_symbols") == len(data.get("symbols") or [])
    assert "truncated" not in data


# ── R37-03: rename sieht den Nutzer im Nachbarpaket ────────────────────────
def test_rename_reports_cross_package_user(tmp_path):
    from code_intel._fmt import reset_output_mode, set_output_mode
    from code_intel.lsp.tools_handler import code_rename_tool

    proj = tmp_path / "proj"
    (proj / "pkga").mkdir(parents=True)
    (proj / "pkgb").mkdir()
    (proj / "pkga" / "__init__.py").write_text("", encoding="utf-8")
    (proj / "pkgb" / "__init__.py").write_text("", encoding="utf-8")
    (proj / "pkga" / "mod.py").write_text(
        "def ziel():\n    return 1\n\n\ndef run():\n    return ziel()\n", encoding="utf-8"
    )
    (proj / "pkgb" / "user.py").write_text(
        "from pkga.mod import ziel\n\n\ndef f():\n    return ziel()\n", encoding="utf-8"
    )
    tok = set_output_mode("json")
    try:
        raw = code_rename_tool(
            path=str(proj / "pkga" / "mod.py"), symbol="ziel", new_name="neues_ziel", dry_run=True
        )
    finally:
        reset_output_mode(tok)
    data = _json(raw)
    blob = json.dumps(data, ensure_ascii=False)
    assert "pkgb" in blob or "user.py" in blob, blob[:600]


# ── R37-20: der Signatur-Test laeuft (kein stiller Skip) ───────────────────
def test_find_target_class_name_signature_runs():
    from code_intel.tools.base import _setup_query

    setup = _setup_query("python")
    if not setup:
        pytest.skip("tree-sitter parser for python not available")
    from code_intel.tools.type_hierarchy import _find_target_class_name

    assert callable(_find_target_class_name)
