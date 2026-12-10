"""R42-Fixwelle 2 — die vier Schreibpfad-P2.

1. ``replace_body`` prueft den Kandidaten mit ``ast.parse``; ``return`` ausserhalb
   einer Funktion ist grammatisch erlaubt, aber nicht kompilierbar.
2. ``batch_refactor``: der ``$1``-Guard hing an ``_is_code_fragment(pattern)``, und
   ``$`` steht selbst in ``_REGEX_HINT_RE`` — ein Muster mit Metavariable galt als
   Regex, ``foo($A)`` + ``bar($1)`` loeschte das Argument.
3. ``_shift_body`` hob Zeilen INNERHALB eines mehrzeiligen Literals an und
   aenderte damit den Literalwert.
4. ``code_migration`` defaultete auf ``**/*.ts``; in Python/Go-Projekten lief es
   still leer.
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


# ── 1. compile() statt ast.parse ──────────────────────────────────────────

def test_replace_body_nimmt_nicht_kompilierbaren_rumpf_nicht(tmp_path, json_mode):
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    f = tmp_path / "m.py"
    original = "class A:\n    pass\n"
    f.write_text(original, encoding="utf-8")
    body = "class A:\n        return 42\n"
    # Vorbedingung: genau die Luecke zwischen den beiden Pruefungen
    ast.parse(body)

    out = json.loads(code_replace_body_tool(
        path=str(f), symbol="A", new_body=body, dry_run=False,
    ))

    assert out.get("status") == "error", out
    assert "SyntaxError" in str(out.get("error", "")), out
    assert f.read_text(encoding="utf-8") == original


def test_replace_body_gueltiger_rumpf_bleibt_nutzbar(tmp_path, json_mode):
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    f = tmp_path / "m.py"
    f.write_text("class A:\n    pass\n", encoding="utf-8")

    out = json.loads(code_replace_body_tool(
        path=str(f), symbol="A",
        new_body="class A:\n    def m(self):\n        return 42\n", dry_run=False,
    ))

    assert out.get("status") == "ok", out
    assert f.read_text(encoding="utf-8") == "class A:\n    def m(self):\n        return 42\n"


# ── 2. $1-Guard im batch unabhaengig vom Muster ───────────────────────────

def test_batch_numeric_capture_mit_metavariable_abgelehnt(tmp_path, json_mode):
    from code_intel.tools.batch import code_batch_refactor_tool

    f = tmp_path / "m.py"
    f.write_text("foo(1)\n", encoding="utf-8")

    out = json.loads(code_batch_refactor_tool(
        path=str(tmp_path), pattern="foo($A)", rewrite="bar($1)",
        language="python", dry_run=False,
    ))

    assert out.get("status") == "error", out
    assert "$1" in str(out.get("error", "")), out
    assert f.read_text(encoding="utf-8") == "foo(1)\n"


def test_batch_named_capture_bleibt_nutzbar(tmp_path, json_mode):
    from code_intel.tools.batch import code_batch_refactor_tool

    f = tmp_path / "m.py"
    f.write_text("foo(1)\n", encoding="utf-8")

    out = json.loads(code_batch_refactor_tool(
        path=str(tmp_path), pattern="foo($A)", rewrite="bar($A)",
        language="python", dry_run=False,
    ))

    assert f.read_text(encoding="utf-8") == "bar(1)\n", out


def test_batch_mehrfach_capture_im_rewrite_abgelehnt(tmp_path, json_mode):
    from code_intel.tools.batch import code_batch_refactor_tool

    f = tmp_path / "m.py"
    f.write_text("def a(x):\n    return x\n", encoding="utf-8")

    out = json.loads(code_batch_refactor_tool(
        path=str(tmp_path), pattern="def a($$$ARGS): $$$BODY", rewrite="def b($$$ARGS): $$$BODY",
        language="python", dry_run=False,
    ))

    assert out.get("status") == "error", out
    assert f.read_text(encoding="utf-8") == "def a(x):\n    return x\n"


def test_batch_regex_pattern_wird_nicht_blockiert(tmp_path, json_mode):
    """Ein Regex-Muster mit echten Gruppen darf der neue Guard nicht abweisen.

    (Ob der Treffer zustande kommt, haengt am ast-grep-Zweig und ist hier nicht
    der Punkt — nur die Absage darf nicht feuern. R7-Vertrag.)
    """
    from code_intel.tools.batch import code_batch_refactor_tool

    f = tmp_path / "m.py"
    f.write_text("foo(41)\n", encoding="utf-8")

    out = json.loads(code_batch_refactor_tool(
        path=str(tmp_path), pattern=r"foo\((\d+)\)", rewrite="bar($1)",
        language="python", dry_run=False,
    ))

    assert "$1" not in str(out.get("error", "")), out


# ── 3. _shift_body literal-sicher ─────────────────────────────────────────

def test_literal_continuation_lines_erkennt_mehrzeilige_strings():
    from code_intel.tools.ast_edit_tools.replace_body import _literal_continuation_lines

    text = (
        "def f():\n"
        '    """eins\n'
        "zwei\n"
        '    """\n'
        "    return 1\n"
    )
    protected = _literal_continuation_lines(text)
    assert protected == {3, 4}, protected

    assert _literal_continuation_lines('x = "einzeilig"\n') == set()


def test_shift_body_laesst_literal_inhalt_stehen(tmp_path, json_mode):
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    f = tmp_path / "k.py"
    f.write_text("class K:\n    def f(self):\n        return 1\n", encoding="utf-8")
    flat_body = (
        "def f(self):\n"
        '    """Line one.\n'
        "Line two inside literal.\n"
        '"""\n'
        '    return len(self.__doc__ or "")\n'
    )

    out = json.loads(code_replace_body_tool(
        path=str(f), symbol="K/f", new_body=flat_body, dry_run=False,
    ))

    assert out.get("status") == "ok", out
    tree = ast.parse(f.read_text(encoding="utf-8"))
    cls = [n for n in tree.body if isinstance(n, ast.ClassDef)][0]
    meth = [n for n in cls.body if isinstance(n, ast.FunctionDef)][0]
    doc = next(
        n.value for n in ast.walk(meth)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and "Line one" in n.value
    )
    assert doc == "Line one.\nLine two inside literal.\n", repr(doc)


# ── 4. code_migration: Glob aus Sprache bzw. Projekt ──────────────────────

def test_migration_glob_aus_sprache(tmp_path, json_mode):
    from code_intel.tools.migration import code_migration_tool

    (tmp_path / "a.py").write_text("foo(1)\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("foo(2)\n", encoding="utf-8")
    (tmp_path / "c.txt").write_text("foo(3)\n", encoding="utf-8")

    out = json.loads(code_migration_tool(
        path=str(tmp_path), dry_run=False,
        rules=[{"name": "r", "pattern": "foo($A)", "rewrite": "bar($A)",
                "language": "python"}],
    ))

    assert out.get("total_files_changed") == 2, out
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == "bar(1)\n"
    assert (tmp_path / "c.txt").read_text(encoding="utf-8") == "foo(3)\n"


def test_migration_glob_aus_projektbaum(tmp_path, json_mode):
    from code_intel.tools.migration import code_migration_tool

    (tmp_path / "x.go").write_text(
        "package main\n\nfunc foo(n int) int { return n }\n\nfunc use() int { return foo(1) }\n",
        encoding="utf-8",
    )

    out = json.loads(code_migration_tool(
        path=str(tmp_path), dry_run=False,
        rules=[{"name": "g", "pattern": "foo($A)", "rewrite": "bar($A)"}],
    ))

    assert "return bar(1)" in (tmp_path / "x.go").read_text(encoding="utf-8"), out


def test_migration_unbekannte_sprache_meldet_fehler(tmp_path, json_mode):
    from code_intel.tools.migration import code_migration_tool

    (tmp_path / "notes.txt").write_text("foo(1)\n", encoding="utf-8")

    out = json.loads(code_migration_tool(
        path=str(tmp_path), dry_run=True,
        rules=[{"name": "r", "pattern": "foo($A)", "rewrite": "bar($A)",
                "language": "klingon"}],
    ))

    blob = json.dumps(out, ensure_ascii=False)
    assert "unbekannte Sprache" in blob, blob[:400]
    assert out.get("total_files_changed") == 0, out


def test_migration_ohne_code_dateien_ist_null_lauf(tmp_path, json_mode):
    """Ein Baum ohne Code-Dateien ist ein ehrlicher Null-Lauf, kein Fehler."""
    from code_intel.tools.migration import code_migration_tool

    (tmp_path / "notes.txt").write_text("foo(1)\n", encoding="utf-8")

    out = json.loads(code_migration_tool(
        path=str(tmp_path), dry_run=True,
        rules=[{"name": "r", "pattern": "foo($A)", "rewrite": "bar($A)"}],
    ))

    assert out.get("status") == "ok", out
    assert out.get("errors") == 0, out
    assert out.get("total_files_changed") == 0, out


def test_migration_rule_report_nennt_den_glob(tmp_path, json_mode):
    """Der Regel-Report zeigt, welcher Glob benutzt wurde (Auditierbarkeit)."""
    from code_intel.tools.migration import code_migration_tool

    (tmp_path / "a.py").write_text("foo(1)\n", encoding="utf-8")

    out = json.loads(code_migration_tool(
        path=str(tmp_path), dry_run=True,
        rules=[{"name": "r", "pattern": "foo($A)", "rewrite": "bar($A)"}],
    ))

    assert out["results"][0]["file_glob"] == ["**/*.py", "**/*.pyi"], out["results"][0]


def test_rule_globs_expliziter_glob_gewinnt(tmp_path):
    from code_intel.tools.migration import _rule_globs

    assert _rule_globs("**/*.txt", "", tmp_path) == ["**/*.txt"]
    assert _rule_globs("", "python", tmp_path) == ["**/*.py", "**/*.pyi"]
