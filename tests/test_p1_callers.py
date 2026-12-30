"""P1/t4: code_callers — Callgraph-Kanten nutzen, Docstring-Treffer filtern."""

from __future__ import annotations

import json
from pathlib import Path

import code_intel.lsp.call_hierarchy as ch


def _sample(tmp_path: Path) -> Path:
    mod = tmp_path / "mod.py"
    mod.write_text(
        '"""Modul-Doku: ruft foo() intern."""\n'
        "\n"
        "def foo():\n"
        "    return 1\n"
        "\n"
        "def user():\n"
        "    return foo()\n",
        encoding="utf-8",
    )
    return mod


def test_comment_or_string_line_python(tmp_path):
    mod = _sample(tmp_path)
    # Zeile 1 ist Modul-Docstring mit "foo()"-Text
    assert ch._comment_or_string_line(str(mod), 1) is True
    # Zeile 3 ist def -> keine Doku
    assert ch._comment_or_string_line(str(mod), 3) is False
    # Zeile 7 ist ein echter Aufruf
    assert ch._comment_or_string_line(str(mod), 7) is False


def test_comment_or_string_line_inline_string_is_code(tmp_path):
    f = tmp_path / "x.py"
    f.write_text('msg = "ruft foo() auf"\n', encoding="utf-8")
    assert ch._comment_or_string_line(str(f), 1) is False


def test_comment_or_string_line_comment(tmp_path):
    f = tmp_path / "c.py"
    f.write_text("x = 1  # foo() im Kommentar\n", encoding="utf-8")
    assert ch._comment_or_string_line(str(f), 1) is False
    f2 = tmp_path / "c2.py"
    f2.write_text("# foo() nur Kommentar\n", encoding="utf-8")
    assert ch._comment_or_string_line(str(f2), 1) is True


def test_callers_merges_callgraph_and_drops_docstring(tmp_path, monkeypatch):
    mod = _sample(tmp_path)
    doc_file = tmp_path / "doc.py"
    doc_file.write_text('"""Doku: foo() wird aufgerufen"""\n', encoding="utf-8")
    real_caller = tmp_path / "other.py"
    real_caller.write_text("from mod import foo\nfoo()\n", encoding="utf-8")

    monkeypatch.setattr(ch, "_resolve_target_and_lang", lambda *a, **k: (str(mod), "python", 1))
    monkeypatch.setattr(ch, "_try_lsp_callers", lambda *a, **k: ([], None))
    monkeypatch.setattr(
        ch, "_fallback_reference_callers",
        lambda *a, **k: [{"file": str(doc_file), "line": 1, "column": None, "text": "Doku"}],
    )
    monkeypatch.setattr(ch, "_callers_from_ast_tree", lambda *a, **k: [])
    monkeypatch.setattr(
        ch, "_callers_from_callgraph",
        lambda *a, **k: [{"file": str(real_caller), "line": 2, "column": None,
                          "text": "foo()", "caller": "<module>"}],
    )

    raw = ch.code_callers_tool(path=str(mod), symbol="foo")
    data = json.loads(raw)
    assert data.get("status") == "ok", data
    files = [c["file"] for c in data["callers"]]
    assert str(real_caller) in files, data["callers"]
    assert str(doc_file) not in files, "Docstring-Zeile darf kein Aufrufer sein"
    assert "callgraph" in str(data.get("method", "")), data.get("method")
