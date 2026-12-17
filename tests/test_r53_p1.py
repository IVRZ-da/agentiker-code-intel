"""Runde 53, Welle 1 — die acht P1-Befunde (R53-01..08) plus R53-10/21/31.

Jeder Test entspricht einem Lauf aus `references/bughunt-runde53*.md`.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


# --- R53-01: Dekorator-Spanne zaehlt Klammern nicht in Strings/Kommentaren --


def test_decorator_with_closing_paren_in_string_stays_with_symbol(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.insert import code_insert_before_tool

    target = tmp_path / "m.py"
    target.write_text('x = 1\n@dec(")")\ndef old():\n    return 1\n', encoding="utf-8")
    out = _json(code_insert_before_tool(
        str(target), "old", "def new():\n    return 9\n", dry_run=False
    ))
    assert out["status"] == "ok", out
    after = target.read_text(encoding="utf-8")
    assert after == (
        'x = 1\ndef new():\n    return 9\n\n@dec(")")\ndef old():\n    return 1\n'
    ), after


def test_decorator_with_closing_paren_in_comment_stays_with_symbol(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.safe_delete import code_safe_delete_tool

    target = tmp_path / "m.py"
    target.write_text('x = 1\n@dec()  # )\ndef old():\n    return 1\n', encoding="utf-8")
    out = _json(code_safe_delete_tool(str(target), "old", dry_run=False, force=True))
    assert out["status"] == "ok", out
    assert target.read_text(encoding="utf-8") == "x = 1\n"


def test_bracket_counts_ignores_strings_and_comments():
    from code_intel.tools.ast_edit_tools.base import _bracket_counts

    assert _bracket_counts(b'@dec(")")', "python") == (1, 1)
    assert _bracket_counts(b"@dec()  # )", "python") == (1, 1)
    assert _bracket_counts(b'@dec(")")') == (1, 2)  # ohne Sprache: alter Rohpfad


# --- R53-03: JS/TS-Template mit Backtick in ${} ---------------------------


def test_js_template_with_nested_backtick_in_expression_keeps_literal_intact():
    from code_intel.tools.ast_edit_tools.base import _indent_block

    code = (
        "    bar() {\n"
        "      const s = `outer ${\n"
        "        `inner\n"
        "CONTENT`\n"
        "      } tail`;\n"
        "    }"
    )
    out = _indent_block(code, 4, language="javascript")
    assert "\nCONTENT`\n" in out, out


def test_js_template_without_nesting_still_indents_code_lines():
    from code_intel.tools.ast_edit_tools.base import _indent_block

    code = "    bar() {\n      return 1;\n    }"
    out = _indent_block(code, 4, language="javascript")
    assert out.split("\n")[1] == "      return 1;"


# --- R53-02 / R53-10: migration-Platzhalter und escaped Dollar ------------


def test_migration_rejects_numeric_placeholder_and_writes_nothing(tmp_path: Path):
    from code_intel.tools.migration import code_migration_tool

    target = tmp_path / "a.js"
    target.write_text("foo(1);\n", encoding="utf-8")
    out = _json(code_migration_tool(
        path=str(tmp_path),
        rules=[{"pattern": "foo($A)", "rewrite": "bar($1)"}],
        dry_run=False,
    ))
    assert out["status"] != "ok", out
    assert "$1" in json.dumps(out)
    assert target.read_text(encoding="utf-8") == "foo(1);\n"


def test_migration_rejects_braced_placeholder(tmp_path: Path):
    from code_intel.tools.migration import code_migration_tool

    target = tmp_path / "b.py"
    target.write_text("print(1)\n", encoding="utf-8")
    out = _json(code_migration_tool(
        path=str(tmp_path),
        rules=[{"pattern": "print($A)", "rewrite": "print('${X}')"}],
        dry_run=False,
    ))
    assert out["status"] != "ok", out
    assert target.read_text(encoding="utf-8") == "print(1)\n"


def test_migration_escaped_dollar_is_literal(tmp_path: Path):
    from code_intel.tools.migration import code_migration_tool

    target = tmp_path / "c.js"
    target.write_text("log(1);\n", encoding="utf-8")
    out = _json(code_migration_tool(
        path=str(tmp_path),
        rules=[{"pattern": "log($A)", "rewrite": "log('\\$HOME')"}],
        dry_run=False,
    ))
    assert out["status"] == "ok", out
    assert target.read_text(encoding="utf-8") == "log('$HOME');\n"


# --- R53-04: f-String-Scanner und ':' in ()/[] ----------------------------


def test_module_only_reference_keeps_expression_after_colon_in_brackets():
    from code_intel.lsp.tools_handler import _module_only_reference

    assert _module_only_reference("def f(y):\n    return f'{(y := alpha)}'\n", "alpha") is False
    assert _module_only_reference("def f(arr, low):\n    return f'{arr[low:alpha]}'\n", "alpha") is False
    assert _module_only_reference("def f():\n    return f'{(lambda: alpha)()}'\n", "alpha") is False


def test_module_only_reference_still_detects_format_spec_field():
    from code_intel.lsp.tools_handler import _module_only_reference, _strip_strings_keep_fexprs

    src = "def f(x):\n    return f'{x:>{alpha}}'\n"
    assert "alpha" in _strip_strings_keep_fexprs(src)
    assert _module_only_reference(src, "alpha") is False


# --- R53-05: search_by_error fuer JS/JSX ----------------------------------


def test_search_by_error_scans_javascript_and_jsx(tmp_path: Path):
    from code_intel.tools.search_by_error import code_search_by_error_tool

    (tmp_path / "a.js").write_text("function f(){ throw new Error('x'); }\n", encoding="utf-8")
    (tmp_path / "b.jsx").write_text(
        "export default function F(){ throw new Error('y'); }\n", encoding="utf-8"
    )
    out = _json(code_search_by_error_tool(path=str(tmp_path), error="Error"))
    assert out["files_scanned"] == 2, out
    assert out["total"] >= 2, out


# --- R53-06: Legacy-Fassade validiert Typ/Enum ----------------------------


def test_legacy_symbols_rejects_unknown_kind(tmp_path: Path):
    from code_intel._legacy_facade import legacy_facade
    from code_intel.tools.symbols_extractor import CODE_SYMBOLS_SCHEMA, _handle_code_symbols

    target = tmp_path / "s.py"
    target.write_text("def alpha():\n    pass\n", encoding="utf-8")
    wrapped = legacy_facade(CODE_SYMBOLS_SCHEMA, _handle_code_symbols)
    out = _json(wrapped({"path": str(target), "kind": "banana"}))
    assert out["status"] == "error", out
    assert "kind" in out["error"]


def test_legacy_unused_rejects_string_kinds(tmp_path: Path):
    from code_intel._legacy_facade import legacy_facade
    from code_intel.tools.unused import CODE_UNUSED_FINDER_SCHEMA, _handle_code_unused_finder

    (tmp_path / "s.py").write_text("import os\n", encoding="utf-8")
    wrapped = legacy_facade(CODE_UNUSED_FINDER_SCHEMA, _handle_code_unused_finder)
    out = _json(wrapped({"path": str(tmp_path), "kinds": "banana"}))
    assert out["status"] == "error", out


def test_legacy_rejects_negative_max_results(tmp_path: Path):
    from code_intel._legacy_facade import legacy_facade
    from code_intel.tools.symbols_extractor import CODE_SYMBOLS_SCHEMA, _handle_code_symbols

    target = tmp_path / "s.py"
    target.write_text("def alpha():\n    pass\n", encoding="utf-8")
    wrapped = legacy_facade(CODE_SYMBOLS_SCHEMA, _handle_code_symbols)
    out = _json(wrapped({"path": str(target), "max_results": -1}))
    assert out["status"] == "error", out


def test_legacy_valid_call_still_works(tmp_path: Path):
    from code_intel._legacy_facade import legacy_facade
    from code_intel.tools.symbols_extractor import CODE_SYMBOLS_SCHEMA, _handle_code_symbols

    target = tmp_path / "s.py"
    target.write_text("def alpha():\n    pass\n", encoding="utf-8")
    wrapped = legacy_facade(CODE_SYMBOLS_SCHEMA, _handle_code_symbols)
    out = _json(wrapped({"path": str(target), "kind": "function"}))
    assert out["status"] == "ok", out
    assert out["symbol_count"] == 1


# --- R53-07: Suchtext mit fuehrendem [ oder { -----------------------------


def test_error_payload_detection_does_not_eat_bracket_queries():
    from code_intel.tools.search_extractor import _looks_like_error_payload

    assert _looks_like_error_payload("[") is False
    assert _looks_like_error_payload("{") is False
    assert _looks_like_error_payload("[1, 2]") is False
    assert _looks_like_error_payload('{"status": "error", "error": "x"}') is True
    assert _looks_like_error_payload("╭── Fehler ──╮") is True


def test_search_query_bracket_is_text_search(tmp_path: Path):
    from code_intel.tools.search_extractor import code_search_tool

    target = tmp_path / "s.py"
    target.write_text("def alpha():\n    arr = [1, 2]\n    return arr[0]\n", encoding="utf-8")
    out = _json(code_search_tool(path=str(target), query="["))
    assert out["status"] == "ok", out
    assert out.get("mode") == "text-fallback", out
    assert out.get("match_count", 0) >= 1, out


# --- R53-08 / R53-31: todo_finder ----------------------------------------


def _init_repo(path: Path, files: dict) -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "."], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "a@b.c"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=path, check=True)
    for name, content in files.items():
        p = path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=path, check=True)


def test_todo_finder_rejects_invalid_regex(tmp_path: Path):
    from code_intel.tools.git import code_todo_finder_tool

    _init_repo(tmp_path, {"t.py": "# TODO: eins\nx = 1\n"})
    out = _json(code_todo_finder_tool(str(tmp_path), include_patterns=["[z-a]"]))
    assert out["status"] == "error", out
    assert "include_patterns" in out["error"]


def test_todo_finder_rejects_empty_pattern_and_empty_list(tmp_path: Path):
    from code_intel.tools.git import code_todo_finder_tool

    _init_repo(tmp_path, {"t.py": "# TODO: eins\nx = 1\n"})
    out = _json(code_todo_finder_tool(str(tmp_path), include_patterns=[""]))
    assert out["status"] == "error", out
    out = _json(code_todo_finder_tool(str(tmp_path), include_patterns=[]))
    assert out["status"] == "error", out


def test_todo_finder_missing_path_is_named(tmp_path: Path):
    from code_intel.tools.git import code_todo_finder_tool

    _init_repo(tmp_path, {"t.py": "# TODO: eins\n"})
    out = _json(code_todo_finder_tool(str(tmp_path / "nope.py")))
    assert out["status"] == "error", out
    assert "Path not found" in out["error"]


def test_todo_finder_limits_scan_to_given_path(tmp_path: Path):
    from code_intel.tools.git import code_todo_finder_tool

    _init_repo(tmp_path, {
        "sub/todo.py": "# TODO: hier\nx = 1\n",
        "other/file.py": "# TODO: woanders\nx = 2\n",
    })
    out = _json(code_todo_finder_tool(str(tmp_path / "sub")))
    assert out["status"] == "ok", out
    assert out["total"] == 1, out
    assert out["findings"][0]["file"].endswith("sub/todo.py"), out

    out_file = _json(code_todo_finder_tool(str(tmp_path / "sub" / "todo.py")))
    assert out_file["status"] == "ok", out_file
    assert out_file["total"] == 1, out_file


def test_todo_finder_returns_full_findings_without_silent_precap(tmp_path: Path):
    from code_intel.tools.git import code_todo_finder_tool

    body = "".join(f"# TODO: nummer {i}\nx{i} = {i}\n" for i in range(220))
    _init_repo(tmp_path, {"t.py": body})
    out = _json(code_todo_finder_tool(str(tmp_path)))
    assert out["status"] == "ok", out
    assert out["total"] == 220, out
    assert len(out["findings"]) == 220, len(out["findings"])
    assert out["findings"] and out["findings"][-1]["text"]
