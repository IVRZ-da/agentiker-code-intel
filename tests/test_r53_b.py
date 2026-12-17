"""Runde 53, Welle 2 (Lane B) — R53-09/11/22/26/27/28.

Regressionstests fuer die P2/P3-Befunde aus
`references/bughunt-runde53*.md`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


def _need_ast_grep() -> None:
    from code_intel.tools import batch

    if batch._find_ast_grep() is None:
        pytest.skip("ast-grep CLI nicht installiert")


def _mkfifo(path: Path) -> None:
    try:
        os.mkfifo(path)
    except (OSError, AttributeError):
        pytest.skip("kein mkfifo verfuegbar")


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


# --- R53-09: CRLF bei mehrzeiligem Rewrite (migration + batch-CLI) ---------


def test_migration_keeps_crlf_for_multiline_rewrite(tmp_path: Path):
    from code_intel.tools.migration import code_migration_tool

    target = tmp_path / "a.py"
    target.write_bytes(b"foo(1)\r\nfoo(2)\r\n")
    out = _json(code_migration_tool(
        path=str(tmp_path),
        rules=[{"pattern": "foo($A)", "rewrite": "bar(\n    $A\n)"}],
        dry_run=False,
    ))
    assert out["status"] == "ok", out
    data = target.read_bytes()
    assert b"\n" not in data.replace(b"\r\n", b""), data
    assert b"bar(\r\n    1\r\n)" in data, data


def test_batch_refactor_cli_keeps_crlf_for_multiline_rewrite(tmp_path: Path):
    _need_ast_grep()
    from code_intel.tools.batch import code_batch_refactor_tool

    target = tmp_path / "a.py"
    target.write_bytes(b"foo(1)\r\nfoo(2)\r\n")
    out = _json(code_batch_refactor_tool(
        path=str(tmp_path),
        pattern="foo($A)",
        rewrite="bar(\n    $A\n)",
        dry_run=False,
        language="python",
    ))
    assert out.get("used_ast_grep") is True, out
    assert out["status"] == "ok", out
    data = target.read_bytes()
    assert b"\n" not in data.replace(b"\r\n", b""), data
    assert b"bar(\r\n    1\r\n)" in data, data


# --- R53-11: symbols_extractor (nicht der tote Zwilling) -------------------


def test_symbols_extractor_reports_skipped_and_file_errors(tmp_path: Path):
    from code_intel.tools.symbols_extractor import code_symbols_tool

    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("root ignoriert chmod 000")
    (tmp_path / "good.py").write_text(
        "def a():\n    pass\n\ndef b():\n    pass\n", encoding="utf-8"
    )
    secret = tmp_path / "secret.py"
    secret.write_text("def c():\n    pass\n", encoding="utf-8")
    secret.chmod(0)
    _mkfifo(tmp_path / "weird")
    try:
        out = _json(code_symbols_tool(path=str(tmp_path), _raw=True))
    finally:
        secret.chmod(0o644)
    assert out.get("files_skipped") == 1, out
    assert out.get("skipped") == {"not_regular": 1}, out
    assert out.get("file_errors") == 1, out
    assert out.get("status") == "partial", out
    assert "NICHT vollstaendig" in (out.get("warning") or ""), out
    assert out.get("total_symbols", 0) >= 2, out


def test_symbols_extractor_pattern_miss_honest_and_total_symbols(tmp_path: Path):
    from code_intel.tools.symbols_extractor import code_symbols_tool

    target = tmp_path / "s.py"
    target.write_text(
        "def a():\n    pass\n\ndef b():\n    pass\n\ndef c():\n    pass\n",
        encoding="utf-8",
    )
    single = _json(code_symbols_tool(path=str(target), pattern="zzz", _raw=True))
    assert single.get("symbol_count") == 0, single
    assert single.get("total_symbols") == 3, single
    assert "matched pattern" in (single.get("message") or "").lower(), single

    directory = _json(code_symbols_tool(path=str(tmp_path), pattern="zzz", _raw=True))
    assert directory.get("total_symbols") == 3, directory
    assert "matched pattern" in (directory.get("message") or "").lower(), directory


# --- R53-22: batch_refactor ohne stillen changes[:200]-Pre-Cap ------------


def test_batch_refactor_has_no_silent_changes_precap(dispatch, tmp_path: Path):
    (tmp_path / "many.py").write_text(
        "".join(f"foo({i})\n" for i in range(240)), encoding="utf-8"
    )
    out = _json(dispatch["code_edit"]({
        "op": "batch_refactor",
        "path": str(tmp_path),
        "pattern": "foo($A)",
        "rewrite": "bar($A)",
        "language": "python",
        "format": "json",
    }))
    assert out.get("status") in ("ok", "partial"), out
    assert out.get("total_matches") == 240, out
    assert out.get("changes_total") == 240, out
    trunc = out.get("truncated") or {}
    assert trunc.get("of") == 240, out
    assert trunc.get("dropped") == 240 - len(out.get("changes", [])), out


# --- R53-26: replace_body include_decorators Vertrag -----------------------


def test_replace_body_false_rejects_decorator_in_new_body(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    target = tmp_path / "rb.py"
    original = "class S:\n    @old\n    def m(self):\n        return 1\n"
    target.write_text(original, encoding="utf-8")
    out = _json(code_replace_body_tool(
        path=str(target),
        symbol="m",
        new_body="@new\ndef m(self):\n    return 2\n",
        dry_run=False,
        include_decorators=False,
    ))
    assert out.get("status") == "error", out
    assert "include_decorators" in out.get("error", ""), out
    assert target.read_text(encoding="utf-8") == original

    # Entscheidung: True ohne '@'-Zeile behaelt die bestehenden Dekoratoren.
    out2 = _json(code_replace_body_tool(
        path=str(target),
        symbol="m",
        new_body="def m(self):\n    return 2\n",
        dry_run=False,
        include_decorators=True,
    ))
    assert out2.get("status") == "ok", out2
    assert "@old" in target.read_text(encoding="utf-8")


# --- R53-27: migration Symlink ausserhalb Root -----------------------------


def test_migration_counts_symlink_outside_root_as_skipped(tmp_path: Path):
    from code_intel.tools.migration import code_migration_tool

    outside = tmp_path / "outside.py"
    outside.write_text("foo(1)\n", encoding="utf-8")
    root = tmp_path / "root"
    root.mkdir()
    (root / "real.py").write_text("foo(2)\n", encoding="utf-8")
    link = root / "link.py"
    os.symlink(outside, link)

    out = _json(code_migration_tool(
        path=str(root),
        rules=[{"pattern": "foo($A)", "rewrite": "bar($A)"}],
        dry_run=False,
    ))
    assert out.get("status") == "ok", out
    assert out.get("errors") == 0, out
    assert out.get("rule_error_count") == 0, out
    assert out.get("results")[0].get("errors") == [], out
    skipped = [Path(p).name for p in out.get("skipped_symlinks", [])]
    assert "link.py" in skipped, out
    assert out.get("skipped_symlinks_count") == 1, out
    assert outside.read_text(encoding="utf-8") == "foo(1)\n"


# --- R53-28: move entfernt Trailing-Leerzeilen der Zieldatei nicht ----------


def test_move_preserves_target_trailing_blank_lines(tmp_path: Path):
    from code_intel.tools.ast_edit_tools.move import code_move_tool

    source = tmp_path / "src.py"
    target = tmp_path / "tgt.py"
    source.write_text("def foo():\n    return 1\n", encoding="utf-8")
    target.write_text("def bar():\n    return 2\n\n\n\n", encoding="utf-8")
    out = _json(code_move_tool(str(source), "foo", str(target), dry_run=False))
    assert out.get("status") == "ok", out
    text = target.read_text(encoding="utf-8")
    assert text.startswith("def bar():\n    return 2\n\n\n\n"), repr(text)
    assert "def foo():" in text, text
    compile(text, str(target), "exec")
