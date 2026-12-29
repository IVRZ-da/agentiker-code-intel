"""Runde 55 — R55-01/R55-02/R55-11: replace_body auf CR-only-Dateien.

R55-01: ``@new_dec`` im ``new_body`` ersetzte den alten Dekorator auf CR-only
nicht (tree-sitter parst die rohe CR-Quelle als eine Zeile → kein
``decorated_definition``-Elternteil → ``@old_dec`` + ``@new_dec`` im Code).
R55-02: PEP-263-Cookie in Zeile 2 einer CR-only-Datei wurde nicht erkannt
(``raw.split(b"\\n")``) → UTF-8 unter latin-1-Cookie (Mojibake).
R55-11: ``_shift_body``/``_normalize_preindented`` splitteten an ``\\n`` und
scheiterten auf CR-only sichtbar.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


def _json(out):
    return json.loads(out) if isinstance(out, str) else out


def _cr(text: str) -> bytes:
    return text.replace("\n", "\r").encode("utf-8")


def _need_tree_sitter() -> None:
    pytest.importorskip("tree_sitter", reason="tree-sitter not installed")


# --- R55-01 ----------------------------------------------------------------


def test_cr_only_replace_body_new_decorator_replaces_old(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    target = tmp_path / "m.py"
    target.write_bytes(_cr(
        "@old_dec\ndef target(x):\n    return x\n\ndef after():\n    return 2\n"
    ))
    out = _json(code_replace_body_tool(
        str(target), "target", "@new_dec\ndef target(x):\n    return 9",
        dry_run=False, include_decorators=True,
    ))
    assert out["status"] == "ok", out
    raw = target.read_bytes()
    assert raw.count(b"@old_dec") == 0, raw
    assert raw.count(b"@new_dec") == 1, raw
    assert b"\n" not in raw, raw  # CR-only bleibt
    assert compile(raw.decode("utf-8"), "m.py", "exec")


def test_crlf_control_still_replaces_old_decorator(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    target = tmp_path / "m.py"
    target.write_bytes(
        b"@old_dec\r\ndef target(x):\r\n    return x\r\n"
    )
    out = _json(code_replace_body_tool(
        str(target), "target", "@new_dec\ndef target(x):\n    return 9",
        dry_run=False, include_decorators=True,
    ))
    assert out["status"] == "ok", out
    raw = target.read_bytes()
    assert b"@old_dec" not in raw and b"@new_dec" in raw


# --- R55-02 ----------------------------------------------------------------


def test_cr_only_second_line_cookie_is_honoured(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    target = tmp_path / "m.py"
    target.write_bytes(b"\r# -*- coding: latin-1 -*-\rdef target(x):\r    return x\r")
    out = _json(code_replace_body_tool(
        str(target), "target", "def target(x):\n    return '\u00e4'", dry_run=False,
    ))
    assert out["status"] == "ok", out
    raw = target.read_bytes()
    assert b"\xe4" in raw, raw
    assert b"\xc3\xa4" not in raw, raw


def test_lf_second_line_cookie_stays_latin1(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    target = tmp_path / "m.py"
    target.write_bytes(b"\n# -*- coding: latin-1 -*-\ndef target(x):\n    return x\n")
    out = _json(code_replace_body_tool(
        str(target), "target", "def target(x):\n    return '\u00e4'", dry_run=False,
    ))
    assert out["status"] == "ok", out
    raw = target.read_bytes()
    assert b"\xe4" in raw and b"\xc3\xa4" not in raw


# --- R55-11 ----------------------------------------------------------------


def test_cr_only_method_flat_body_gets_shifted(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    target = tmp_path / "m.py"
    target.write_bytes(_cr(
        "class C:\n    def m(self):\n        pass\n\n"
        "    def other(self):\n        return 2\n"
    ))
    out = _json(code_replace_body_tool(
        str(target), "m", "def m(self):\n    return 1", dry_run=False,
    ))
    assert out["status"] == "ok", out
    raw = target.read_bytes()
    assert b"\n" not in raw, raw
    text = raw.decode("utf-8")
    assert "        return 1" in text, text
    assert compile(text, "m.py", "exec")


def test_lf_method_flat_body_control(tmp_path: Path):
    _need_tree_sitter()
    from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool

    target = tmp_path / "m.py"
    target.write_text(
        "class C:\n    def m(self):\n        pass\n", encoding="utf-8"
    )
    out = _json(code_replace_body_tool(
        str(target), "m", "def m(self):\n    return 1", dry_run=False,
    ))
    assert out["status"] == "ok", out
    assert "        return 1" in target.read_text(encoding="utf-8")
