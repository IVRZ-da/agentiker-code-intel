"""R41-Restpunkte: A11 migration-Dateipfad, A12 insert_after-Naht, D02 Fallback-Query,
char-Spalte im type_hierarchy-Payload."""

from __future__ import annotations

import json

import pytest

from code_intel._fmt import reset_output_mode, set_output_mode


@pytest.fixture
def json_mode():
    tok = set_output_mode("json")
    try:
        yield
    finally:
        reset_output_mode(tok)


# ── A11: Dateipfad ist eine Absage ────────────────────────────────────────

def test_migration_lehnt_dateipfad_ab(tmp_path, json_mode):
    from code_intel.tools.migration import code_migration_tool

    f = tmp_path / "one.py"
    f.write_text("import os\n", encoding="utf-8")

    out = json.loads(code_migration_tool(
        path=str(f), rules=[{"pattern": "import os", "rewrite": "import sys"}], dry_run=True,
    ))

    assert out.get("status") == "error", out
    assert "directory" in str(out.get("error", "")), out


def test_migration_verzeichnis_bleibt_bedienbar(tmp_path, json_mode):
    from code_intel.tools.migration import code_migration_tool

    (tmp_path / "a.py").write_text("import os\n", encoding="utf-8")

    out = json.loads(code_migration_tool(
        path=str(tmp_path), rules=[{"pattern": "import os", "rewrite": "import sys"}], dry_run=True,
    ))

    assert out.get("status") == "ok", out


# ── A12: Naht zwischen Symbol, Block und Tail ────────────────────────────

def _insert(tmp_path, name, src, newline, json_mode):
    from code_intel.tools.ast_edit_tools.insert import code_insert_after_tool

    f = tmp_path / name
    f.write_text(src, encoding="utf-8")
    out = json.loads(code_insert_after_tool(
        path=str(f), symbol="a", code="ZED = 1", newline=newline, dry_run=False,
    ))
    assert out.get("status") == "ok", out
    return f.read_text(encoding="utf-8")


def test_insert_after_keine_leerzeile_am_dateiende(tmp_path, json_mode):
    raw = _insert(tmp_path, "a.py", "def a():\n    pass\n", True, json_mode)
    assert raw == "def a():\n    pass\nZED = 1\n", repr(raw)


def test_insert_after_eine_leerzeile_vor_dem_tail(tmp_path, json_mode):
    raw = _insert(tmp_path, "b.py", "def a():\n    pass\n\nZ = 9\n", True, json_mode)
    assert raw == "def a():\n    pass\nZED = 1\n\nZ = 9\n", repr(raw)


def test_insert_after_ohne_trailing_newline_bekommt_einen(tmp_path, json_mode):
    raw = _insert(tmp_path, "c.py", "def a():\n    pass", True, json_mode)
    assert raw == "def a():\n    pass\nZED = 1\n", repr(raw)


def test_insert_after_newline_false_haengt_direkt_an(tmp_path, json_mode):
    raw = _insert(tmp_path, "d.py", "def a():\n    pass\n", False, json_mode)
    assert raw == "def a():\n    pass\nZED = 1\n", repr(raw)


# ── D02: kein sprachgemischter Fallback ──────────────────────────────────

def test_setup_query_ohne_eintrag_ist_none(json_mode):
    from code_intel.tools.base import _setup_query

    assert _setup_query("ruby") is None


def test_symbol_queries_deckt_die_sprachen():
    from code_intel.tools import base as base_mod

    for key in ("python", "javascript", "typescript", "tsx", "go", "rust", "java"):
        assert key in base_mod._SYMBOL_QUERIES, key


def test_kein_gemischter_fallback_mehr():
    import inspect

    from code_intel.tools import base as base_mod

    src = inspect.getsource(base_mod._setup_query)
    assert "function_declaration" not in src, "sprachgemischter Fallback ist zurueck"


# ── character im type_hierarchy-Payload ─────────────────────────────────

def test_type_hierarchy_payload_hat_eine_spalte(tmp_path, json_mode):
    pytest.importorskip("tree_sitter")
    from code_intel.lsp.tools_core import code_type_hierarchy_tool

    f = tmp_path / "t.py"
    f.write_text("class Base:\n    pass\n\n\nclass Sub(Base):\n    pass\n", encoding="utf-8")

    out = json.loads(code_type_hierarchy_tool(str(f), line=5, direction="super"))

    assert isinstance(out.get("character"), int), out
    assert out.get("character") >= 1, out
