"""Runde 54, Welle 1 — R54-02 (Dekorator-Spanne) und R54-06 (replace_body).

R54-02: mehrzeilige Dekoratoren mit Triple-String oder Backslash-Fortsetzung
verloren den Dekorator an die neu eingefuegte Funktion. R54-06: eine fuehrende
Kommentarzeile im new_body versteckte '@' vor der Dekorator-Erkennung, sodass
alter und neuer Dekorator zugleich in der Datei landeten.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("tree_sitter", reason="tree-sitter not installed")


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


def _cr(text: str) -> bytes:
    return text.replace("\n", "\r").encode("utf-8")


# --- R54-02: Mehzeilige Dekoratoren ----------------------------------------


def test_insert_before_triple_string_decorator_stays_with_old(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.insert import code_insert_before_tool

    target = tmp_path / "m.py"
    target.write_text('x = 1\n@dec("""\nhello\n""")\ndef old():\n    return 1\n', encoding="utf-8")
    out = _json(code_insert_before_tool(
        str(target), "old", "def new():\n    return 9", dry_run=False,
    ))
    assert out["status"] == "ok", out
    text = target.read_text(encoding="utf-8")
    assert text == (
        'x = 1\ndef new():\n    return 9\n@dec("""\nhello\n""")\ndef old():\n    return 1\n'
    ), text


def test_insert_before_backslash_decorator_stays_with_old(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.insert import code_insert_before_tool

    target = tmp_path / "m.py"
    target.write_text('x = 1\n@dec \\\n    ("x")\ndef old():\n    return 1\n', encoding="utf-8")
    out = _json(code_insert_before_tool(
        str(target), "old", "def new():\n    return 9", dry_run=False,
    ))
    assert out["status"] == "ok", out
    text = target.read_text(encoding="utf-8")
    assert text.index("def new") < text.index("@dec")
    assert text.index("@dec") < text.index("def old")
    compile(text, "m.py", "exec")


def test_safe_delete_triple_string_decorator_removed_with_symbol(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.safe_delete import code_safe_delete_tool

    target = tmp_path / "m.py"
    target.write_text(
        'x = 1\n@dec("""\nhello\n""")\ndef old():\n    return 1\n\ndef keep():\n    return 2\n',
        encoding="utf-8",
    )
    out = _json(code_safe_delete_tool(str(target), "old", dry_run=False, force=True))
    assert out["status"] == "ok", out
    text = target.read_text(encoding="utf-8")
    assert "@dec" not in text and "def old" not in text, text
    assert "def keep" in text, text


def test_triple_string_decorator_on_cr_only_file_stays_with_old(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.insert import code_insert_before_tool

    target = tmp_path / "m.py"
    target.write_bytes(_cr('x = 1\n@dec("""\nhello\n""")\ndef old():\n    return 1\n'))
    out = _json(code_insert_before_tool(
        str(target), "old", "def new():\n    return 9", dry_run=False,
    ))
    assert out["status"] == "ok", out
    data = target.read_bytes()
    assert b"\n" not in data, data
    text = data.decode("utf-8")
    assert text.index("def new") < text.index("@dec") < text.index("def old")


def test_prettier_decorator_in_class_safe_delete(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.safe_delete import code_safe_delete_tool

    target = tmp_path / "m.py"
    target.write_text(
        "class C:\n    @dec(\n        arg\n    )\n    def method(self):\n        return 1\n"
        "\n    def other(self):\n        return 2\n",
        encoding="utf-8",
    )
    out = _json(code_safe_delete_tool(str(target), "C/method", dry_run=False, force=True))
    assert out["status"] == "ok", out
    text = target.read_text(encoding="utf-8")
    assert "def method" not in text and "@dec" not in text, text
    assert "class C" in text and "def other" in text, text
    compile(text, "m.py", "exec")


# --- R54-06: replace_body Dekorator-Erkennung mit Kommentarzeile ----------


def test_replace_body_comment_before_decorator_replaces_old_decorator(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    target = tmp_path / "m.py"
    target.write_text("@old_dec\ndef target(x):\n    return x\n", encoding="utf-8")
    out = _json(code_replace_body_tool(
        str(target), "target",
        "# leading comment\n@new_dec\ndef target(x):\n    return 1",
        dry_run=False, include_decorators=True,
    ))
    assert out["status"] == "ok", out
    text = target.read_text(encoding="utf-8")
    assert "@old_dec" not in text, text
    assert "@new_dec" in text and "# leading comment" in text, text


def test_replace_body_comment_before_decorator_rejected_when_excluded(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    target = tmp_path / "m.py"
    before = "@old_dec\ndef target(x):\n    return x\n"
    target.write_text(before, encoding="utf-8")
    out = _json(code_replace_body_tool(
        str(target), "target",
        "# leading comment\n@new_dec\ndef target(x):\n    return 1",
        dry_run=False, include_decorators=False,
    ))
    assert out["status"] == "error", out
    assert "include_decorators=False" in out["error"], out
    assert target.read_text(encoding="utf-8") == before


def test_body_starts_with_decorator_skips_comment_lines():
    from code_intel.tools.ast_edit_tools.replace_body import _body_starts_with_decorator

    assert _body_starts_with_decorator("# c\n@dec\ndef f():\n    pass") is True
    assert _body_starts_with_decorator("\n# c\n\n  @dec\ndef f(): pass") is True
    assert _body_starts_with_decorator("// c\n@dec\nclass A {}") is True
    assert _body_starts_with_decorator("def f():\n    pass") is False
    assert _body_starts_with_decorator("# nur ein Kommentar") is False
