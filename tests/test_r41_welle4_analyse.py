"""R41 Welle 4, Analyse: A10 leerer Rewrite, C05 anonyme Klasse, C07 Kurzname,
total_unused bei Datei ohne Importe."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("tree_sitter")

from code_intel._fmt import reset_output_mode, set_output_mode
from code_intel.tools.batch import code_batch_refactor_tool
from code_intel.tools.unused import code_unused_finder_tool
from code_intel.tools.type_hierarchy import (
    _PYTHON_CLASS_EXTENDS,
    _ast_type_hierarchy_supertypes,
    _scan_subtypes_in_project,
)


@pytest.fixture
def json_mode():
    tok = set_output_mode("json")
    try:
        yield
    finally:
        reset_output_mode(tok)


# ── A10: leerer Rewrite ist eine Absage ────────────────────────────────────

@pytest.mark.parametrize("rewrite", ["", "   "])
def test_leerer_rewrite_wird_abgelehnt(tmp_path, json_mode, rewrite):
    f = tmp_path / "a.py"
    f.write_text("def q():\n    return foo(1)\n", encoding="utf-8")

    out = json.loads(code_batch_refactor_tool(
        path=str(f), pattern="foo($A)", rewrite=rewrite, dry_run=False,
    ))

    assert out.get("status") == "error", out
    assert "empty" in str(out.get("error", "")), out
    assert "foo(1)" in f.read_text(encoding="utf-8")


# ── C05: anonyme export-default-Klasse ────────────────────────────────────

def test_anonyme_klasse_hat_supertypes(tmp_path):
    f = tmp_path / "anon.ts"
    f.write_text("export default class extends Base {\n  m() {}\n}\n", encoding="utf-8")

    sup = _ast_type_hierarchy_supertypes(str(f), 1)

    assert sup, "keine Supertypes fuer die anonyme Klasse"
    assert any(s.get("name") == "Base" for s in sup), sup


# ── C07: Kurzname findet volle Namen ──────────────────────────────────────

def test_subtypes_finden_sich_ueber_kurznamen(tmp_path):
    from code_intel.code_tools import _get_language, _get_parser
    from tree_sitter import Query

    (tmp_path / "base.py").write_text("class Root:\n    pass\n", encoding="utf-8")
    (tmp_path / "sub.py").write_text("class Sub(Root):\n    pass\n", encoding="utf-8")

    lang = _get_language("python")
    parser = _get_parser("python")
    pytest.importorskip("tree_sitter")
    q = Query(lang, _PYTHON_CLASS_EXTENDS)

    res = _scan_subtypes_in_project("ns.Root", tmp_path, parser, q, "python")

    assert any(r.get("name") == "Sub" for r in res), res


# ── total_unused bei Datei ohne Importe ───────────────────────────────────

def test_datei_ohne_importe_meldet_null(tmp_path, json_mode):
    f = tmp_path / "empty.py"
    f.write_text("x = 1\n", encoding="utf-8")

    out = json.loads(code_unused_finder_tool(path=str(f)))
    assert out.get("total_unused") == 0, out
