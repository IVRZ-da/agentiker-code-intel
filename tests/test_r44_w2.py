"""Regressionstests der Fixwelle 1 aus Bughunt-Runde 44 (0.6.119).

Thema R44-02: ``_indent_block`` setzte die Symbol-Einrueckung stumpf vor jede
Zeile. Ein Aufrufer, der ``code`` so uebergibt, wie er in der Datei stehen
muesste (4 Spaces fuer eine Methode), bekam 8 — die neue Methode landete im
Rumpf der Nachbarmethode, ``status: ok`` und ``compile`` fehlerfrei.
Bericht: ``references/bughunt-runde44.md``.
"""

import ast
import json

from code_intel.tools.ast_edit_tools.insert import (
    code_insert_after_tool,
    code_insert_before_tool,
)


def _payload(out):
    return out if isinstance(out, dict) else json.loads(out)


def _members(src: str, cls: str = "K"):
    """Namen der direkten Funktions-Kinder von ``cls`` — der Beweis, dass ``b``
    auf Klassenebene steht und nicht im Rumpf von ``a``."""
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == cls:
            return [
                n.name
                for n in node.body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            ]
    return []


KLASSE = "class K:\n    def a(self):\n        return 1\n\n    def c(self):\n        return 3\n"


def test_r44_w2_indented_code_keeps_class_level(tmp_path):
    """Der Kern von R44-02: 4 Spaces im Input duerfen nicht 8 werden."""
    p = tmp_path / "k.py"
    p.write_text(KLASSE, encoding="utf-8")
    data = _payload(code_insert_after_tool(
        path=str(p), symbol="a",
        code="    def b(self):\n        return 2\n",
        dry_run=False,
    ))
    assert data["status"] == "ok", data
    src = p.read_text(encoding="utf-8")
    assert _members(src) == ["a", "b", "c"], src
    assert "        def b" not in src
    compile(src, str(p), "exec")


def test_r44_w2_unindented_code_unchanged(tmp_path):
    """Kontrolle: Code ab Spalte 0 verhaelt sich wie vorher."""
    p = tmp_path / "k.py"
    p.write_text(KLASSE, encoding="utf-8")
    code_insert_after_tool(
        path=str(p), symbol="a",
        code="def b(self):\n    return 2\n",
        dry_run=False,
    )
    src = p.read_text(encoding="utf-8")
    assert _members(src) == ["a", "b", "c"], src


def test_r44_w2_insert_before_same_rule(tmp_path):
    p = tmp_path / "k.py"
    p.write_text(KLASSE, encoding="utf-8")
    code_insert_before_tool(
        path=str(p), symbol="c",
        code="    def b(self):\n        return 2\n",
        dry_run=False,
    )
    src = p.read_text(encoding="utf-8")
    assert _members(src) == ["a", "b", "c"], src


def test_r44_w2_nested_class_uses_inner_indent(tmp_path):
    """Verschachtelte Klasse: Einrueckung kommt vom Symbol, nicht vom Text."""
    p = tmp_path / "n.py"
    p.write_text(
        "class Outer:\n"
        "    class Inner:\n"
        "        def a(self):\n"
        "            return 1\n",
        encoding="utf-8",
    )
    code_insert_after_tool(
        path=str(p), symbol="a",
        code="        def b(self):\n            return 2\n",
        dry_run=False,
    )
    src = p.read_text(encoding="utf-8")
    assert _members(src, "Inner") == ["a", "b"], src
    compile(src, str(p), "exec")


def test_r44_w2_empty_lines_not_padded(tmp_path):
    p = tmp_path / "k.py"
    p.write_text(KLASSE, encoding="utf-8")
    code_insert_after_tool(
        path=str(p), symbol="a",
        code="    def b(self):\n        return 2\n\n    def d(self):\n        return 4\n",
        dry_run=False,
    )
    src = p.read_text(encoding="utf-8")
    assert not any(line != line.rstrip() for line in src.splitlines()), repr(src)
    assert _members(src) == ["a", "b", "d", "c"], src


def test_r44_w2_crlf_file_keeps_line_endings(tmp_path):
    p = tmp_path / "c.py"
    p.write_bytes(KLASSE.replace("\n", "\r\n").encode())
    code_insert_after_tool(
        path=str(p), symbol="a",
        code="    def b(self):\n        return 2\n",
        dry_run=False,
    )
    raw = p.read_bytes()
    assert raw.count(b"\r\n") >= 6
    assert b"\n" not in raw.replace(b"\r\n", b"")
    src = raw.decode()
    assert _members(src) == ["a", "b", "c"], src


def test_r44_w2_dry_run_matches_apply(tmp_path):
    """Der Dry-Run zeigt genau den Block, den der Apply schreibt."""
    p = tmp_path / "k.py"
    p.write_text(KLASSE, encoding="utf-8")
    preview = _payload(code_insert_after_tool(
        path=str(p), symbol="a",
        code="    def b(self):\n        return 2\n",
        dry_run=True,
    ))
    assert "        def b" not in preview["insertion"]
    code_insert_after_tool(
        path=str(p), symbol="a",
        code="    def b(self):\n        return 2\n",
        dry_run=False,
    )
    assert preview["insertion"] in p.read_text(encoding="utf-8")
