"""Runde 52, Welle 1 — P1 aus der Einrueckungslogik (R52-01..05, 15, 16)."""

from __future__ import annotations

import codecs
import json
from pathlib import Path


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


# --- R52-01: Kommentar mit Dreifachquote oeffnet keinen String-Zustand ------


def test_indent_block_comment_with_triple_quotes_keeps_code_indented():
    from code_intel.tools.ast_edit_tools.base import _indent_block

    code = '# note: """ opening\ndef n(self):\n    return 2'
    out = _indent_block(code, 4, language="python")
    lines = out.split("\n")
    assert lines[0] == '    # note: """ opening'
    assert lines[1] == "    def n(self):"
    assert lines[2] == "        return 2"


def test_escaped_triple_quote_inside_docstring_keeps_lines_protected():
    from code_intel.tools.ast_edit_tools.base import _indent_block

    code = 'def n(self):\n    s = """a\\"\\"\\"\nSECRET\n"""\n    return s'
    out = _indent_block(code, 4, language="python")
    assert "\nSECRET\n" in out, out


def test_insert_after_comment_with_triple_quote_stays_in_class(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.insert import code_insert_after_tool

    target = tmp_path / "a.py"
    target.write_text("class K:\n    def old(self):\n        return 1\n", encoding="utf-8")
    out = code_insert_after_tool(
        str(target), "K/old", '# note: """ opening\ndef n(self):\n    return 2',
        dry_run=False,
    )
    data = _json(out)
    assert data.get("status") == "ok", data
    text = target.read_text(encoding="utf-8")
    assert "    def n(self):" in text, text
    assert "\ndef n(self):" not in text, text
    compile(text, str(target), "exec")


# --- R52-02: JS/TS-Template-Literale bleiben Inhalt ------------------------


def test_js_template_literal_content_is_not_reindented():
    from code_intel.tools.ast_edit_tools.base import _indent_block

    code = "newm() {\n  const s = `line1\nCONTENT\nline2`;\n  return s;\n}"
    out = _indent_block(code, 2, language="javascript")
    assert "\nCONTENT\n" in out, out
    assert "\n  CONTENT" not in out, out
    assert out.split("\n")[0] == "  newm() {"


def test_java_text_block_content_is_not_reindented():
    from code_intel.tools.ast_edit_tools.base import _indent_block

    code = 'void n() {\n    var s = """\nRAW\n""";\n}'
    out = _indent_block(code, 4, language="java")
    assert "\nRAW\n" in out, out


def test_js_comment_quotes_do_not_open_string_state():
    from code_intel.tools.ast_edit_tools.base import _indent_block

    code = "// don't break `here`\nfunction n() {\n  return 1;\n}"
    out = _indent_block(code, 2, language="javascript")
    assert out.split("\n")[1] == "  function n() {"
    assert out.split("\n")[2] == "    return 1;"


# --- R52-03: mehrzeilige Dekoratoren in der Symbolspanne -------------------


def test_insert_before_keeps_multiline_decorator_on_old_symbol(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.insert import code_insert_before_tool

    target = tmp_path / "dec.py"
    target.write_text('@dec(\n    "x",\n)\ndef old():\n    return 1\n', encoding="utf-8")
    out = code_insert_before_tool(str(target), "old", "def n():\n    return 2", dry_run=False)
    data = _json(out)
    assert data.get("status") == "ok", data
    text = target.read_text(encoding="utf-8")
    assert text.index("def n():") < text.index("@dec("), text
    assert text.rstrip().endswith("return 1"), text
    compile(text, str(target), "exec")


def test_safe_delete_removes_multiline_decorator(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.safe_delete import code_safe_delete_tool

    target = tmp_path / "dec.py"
    target.write_text('@dec(\n    "x",\n)\ndef old():\n    return 1\n\n\ndef keep():\n    return 2\n',
                      encoding="utf-8")
    out = code_safe_delete_tool(str(target), "old", dry_run=False)
    data = _json(out)
    assert data.get("status") == "ok", data
    text = target.read_text(encoding="utf-8")
    assert "@dec(" not in text, text
    assert "def keep" in text


def test_plain_closing_bracket_before_symbol_is_not_swallowed():
    from code_intel.tools.ast_edit_tools.base import _expand_symbol_span

    src = b"foo(\n    bar)\ndef cur():\n    return 1\n"
    start = src.index(b"def cur")
    span, indent = _expand_symbol_span(src, start)
    assert span == start, (span, start)
    assert indent == 0


# --- R52-04: BOM + Dekorator auf Zeile 1 -----------------------------------


def test_bom_decorator_line1_stays_with_old_symbol(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.insert import code_insert_before_tool

    target = tmp_path / "bomdec.py"
    target.write_bytes(codecs.BOM_UTF8 + b"@dec\ndef old():\n    return 1\n")
    out = code_insert_before_tool(str(target), "old", "def n():\n    return 2", dry_run=False)
    data = _json(out)
    assert data.get("status") == "ok", data
    raw = target.read_bytes()
    assert raw.startswith(codecs.BOM_UTF8), raw[:20]
    assert raw.count(codecs.BOM_UTF8) == 1
    text = raw.decode("utf-8-sig")
    # Dekorator bleibt bei old, nicht am neuen Code
    assert text.index("def n():") < text.index("@dec"), text
    compile(text, str(target), "exec")


def test_bom_comment_line1_is_part_of_span():
    from code_intel.tools.ast_edit_tools.base import _expand_symbol_span

    src = codecs.BOM_UTF8 + b"# note\ndef cur():\n    return 1\n"
    start = src.index(b"def cur")
    span, indent = _expand_symbol_span(src, start)
    assert span == 3, span
    assert indent == 0


# --- R52-05: replace_body mit voreingeruecktem new_body --------------------


def test_replace_body_preindented_new_body_is_not_nested(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    target = tmp_path / "k.py"
    target.write_text(
        "class K:\n    def before(self):\n        pass\n"
        "    def old(self):\n        return 1\n"
        "    def after(self):\n        return 3\n",
        encoding="utf-8",
    )
    out = code_replace_body_tool(
        str(target), "K/old", "    def old(self):\n        return 2", dry_run=False,
    )
    data = _json(out)
    assert data.get("status") == "ok", data
    text = target.read_text(encoding="utf-8")
    assert "        def old(self):" not in text, text
    assert "    def old(self):\n        return 2" in text, text
    compile(text, str(target), "exec")


def test_replace_body_flat_new_body_still_works(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    target = tmp_path / "k.py"
    target.write_text("class K:\n    def old(self):\n        return 1\n", encoding="utf-8")
    out = code_replace_body_tool(
        str(target), "K/old", "def old(self):\n    return 3", dry_run=False,
    )
    data = _json(out)
    assert data.get("status") == "ok", data
    text = target.read_text(encoding="utf-8")
    assert "    def old(self):\n        return 3" in text, text


# --- R52-15/16: Tabs -------------------------------------------------------


def test_strip_columns_keeps_partial_tab_as_spaces():
    from code_intel.tools.ast_edit_tools.base import _strip_columns

    assert _strip_columns("\t    b = 1", 4) == "        b = 1"
    assert _strip_columns("\tx = 1", 8) == "x = 1"


def test_indent_block_uses_tab_width_8_when_converting_rest_tabs():
    from code_intel.tools.ast_edit_tools.base import _indent_block, _visual_width

    code = "def f():\n  \treturn 1"
    out = _indent_block(code, 4, pad_override="    ")
    second = out.split("\n")[1]
    assert _visual_width(second) == 12, (second, _visual_width(second))
