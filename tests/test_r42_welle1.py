"""R42-Fixwelle 1 — die drei P1 der Bughunt-Runde 42.

1. ``code_refactor`` schrieb unaufloesbare Platzhalter (``$$$BODY``, ``$1``)
   woertlich in die Zieldatei; bei ``$$$BODY`` war der ganze Funktionsrumpf weg.
2. ``code_replace_body`` mit leerem ``new_body`` loeschte die Definition und
   meldete ``status: ok``.
3. ``code_insert_after`` strippte mit ``lstrip(b" \\t\\r\\n")`` die Einrueckung
   der Folgezeile; eine Methode rutschte aus ihrer Klasse auf Modulebene.
"""

from __future__ import annotations

import ast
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


# ── 1. Refactor: unaufloesbare Platzhalter ────────────────────────────────

def test_refactor_lehnt_mehrfach_capture_ab(tmp_path, json_mode):
    from code_intel.tools.refactor_extractor import code_refactor_tool

    f = tmp_path / "m.py"
    original = "def alpha(x, y):\n    return x + y\n"
    f.write_text(original, encoding="utf-8")

    out = json.loads(code_refactor_tool(
        path=str(f),
        pattern="def $NAME($$$ARGS): $$$BODY",
        rewrite="def renamed_$NAME($$$ARGS): $$$BODY",
        dry_run=False,
    ))

    assert out.get("status") == "error", out
    assert "$$$" in str(out.get("error", "")), out
    assert f.read_text(encoding="utf-8") == original


def test_refactor_lehnt_numerischen_capture_ab(tmp_path, json_mode):
    from code_intel.tools.refactor_extractor import code_refactor_tool

    f = tmp_path / "m.py"
    f.write_text("foo(1)\n", encoding="utf-8")

    out = json.loads(code_refactor_tool(
        path=str(f), pattern="foo($A)", rewrite="bar($1)", dry_run=False,
    ))

    assert out.get("status") == "error", out
    assert f.read_text(encoding="utf-8") == "foo(1)\n"


def test_refactor_lehnt_unbekannten_platzhalter_ab(tmp_path, json_mode):
    from code_intel.tools.refactor_extractor import code_refactor_tool

    f = tmp_path / "m.py"
    f.write_text("foo(1)\n", encoding="utf-8")

    out = json.loads(code_refactor_tool(
        path=str(f), pattern="foo($A)", rewrite="bar($NICHT_IM_PATTERN)", dry_run=True,
    ))

    assert out.get("status") == "error", out
    assert f.read_text(encoding="utf-8") == "foo(1)\n"


def test_refactor_einzel_capture_bleibt_nutzbar(tmp_path, json_mode):
    from code_intel.tools.refactor_extractor import code_refactor_tool

    f = tmp_path / "m.py"
    f.write_text("foo(1)\n", encoding="utf-8")

    out = json.loads(code_refactor_tool(
        path=str(f), pattern="foo($A)", rewrite="bar($A)", dry_run=False,
    ))

    assert out.get("status") == "ok", out
    assert f.read_text(encoding="utf-8") == "bar(1)\n"


def test_rewrite_placeholder_problem_erkennt_alle_formen():
    from code_intel.tools.pattern import _rewrite_placeholder_problem

    assert _rewrite_placeholder_problem("foo($A)", "bar($A)") is None
    assert _rewrite_placeholder_problem("foo($A)", "bar($1)") is not None
    assert _rewrite_placeholder_problem("def $N(): $$$B", "$$$B") is not None
    assert _rewrite_placeholder_problem("foo($A)", "bar($B)") is not None
    # Klammern im Rewrite sind keine Platzhalter
    assert _rewrite_placeholder_problem("foo($A)", "${A}") is None


# ── 2. replace_body: leerer Rumpf ─────────────────────────────────────────

def test_replace_body_leerer_rumpf_abgelehnt(tmp_path, json_mode):
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    f = tmp_path / "m.py"
    original = "def a():\n    return 1\n\n\ndef b():\n    return 2\n"
    f.write_text(original, encoding="utf-8")

    for leer in ("", "   \n\t"):
        out = json.loads(code_replace_body_tool(
            path=str(f), symbol="a", new_body=leer, dry_run=False,
        ))
        assert out.get("status") == "error", (leer, out)
        assert f.read_text(encoding="utf-8") == original, leer


def test_replace_body_voller_rumpf_bleibt_nutzbar(tmp_path, json_mode):
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    f = tmp_path / "m.py"
    f.write_text("def a():\n    return 1\n", encoding="utf-8")

    out = json.loads(code_replace_body_tool(
        path=str(f), symbol="a", new_body="def a():\n    return 2\n", dry_run=False,
    ))

    assert out.get("status") == "ok", out
    assert "return 2" in f.read_text(encoding="utf-8")


# ── 3. insert_after: Einrueckung der Folgezeile ───────────────────────────

def test_insert_after_haelt_folgemethode_in_der_klasse(tmp_path, json_mode):
    from code_intel.tools.ast_edit_tools.insert import code_insert_after_tool

    f = tmp_path / "k.py"
    f.write_text(
        "class A:\n"
        "    def a(self):\n"
        "        return 1\n"
        "    def b(self):\n"
        "        return 2\n",
        encoding="utf-8",
    )

    out = json.loads(code_insert_after_tool(
        path=str(f), symbol="a", code="def c(self):\n    return 3", dry_run=False,
    ))

    assert out.get("status") == "ok", out
    tree = ast.parse(f.read_text(encoding="utf-8"))
    klassen = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    assert len(klassen) == 1, "Methode ist aus der Klasse gerutscht"
    assert [n.name for n in klassen[0].body if isinstance(n, ast.FunctionDef)] == ["a", "c", "b"]
    assert not [n for n in tree.body if isinstance(n, ast.FunctionDef)], tree.body


def test_insert_after_modul_ebene_bleibt_nutzbar(tmp_path, json_mode):
    from code_intel.tools.ast_edit_tools.insert import code_insert_after_tool

    f = tmp_path / "m.py"
    f.write_text("def a():\n    return 1\n\n\ndef b():\n    return 2\n", encoding="utf-8")

    out = json.loads(code_insert_after_tool(
        path=str(f), symbol="a", code="def c():\n    return 3", dry_run=False,
    ))

    assert out.get("status") == "ok", out
    tree = ast.parse(f.read_text(encoding="utf-8"))
    assert [n.name for n in tree.body if isinstance(n, ast.FunctionDef)] == ["a", "c", "b"]
