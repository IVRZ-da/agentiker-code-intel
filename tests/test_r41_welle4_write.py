"""R41 Welle 4, Write-Pfad: A5 PEP-263, A6 BOM-Einrueckung, A7 Rumpf-Dedent,
A8 CRLF, A9 Encode-Fehler als Fehler.

Braucht tree-sitter (replace_body, refactor); in der Laufzeit-Env vorhanden.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

pytest.importorskip("tree_sitter")

from code_intel._fmt import reset_output_mode, set_output_mode
from code_intel.tools.ast_edit_tools.base import _expand_symbol_span
from code_intel.tools.ast_edit_tools.replace_body import (
    _detect_source_encoding,
    code_replace_body_tool,
)
from code_intel.tools.pattern import _apply_refactor_changes


@pytest.fixture
def json_mode():
    tok = set_output_mode("json")
    try:
        yield
    finally:
        reset_output_mode(tok)


# ── A5: PEP-263-Cookie gewinnt ─────────────────────────────────────────────

def test_latin1_cookie_bleibt_latin1(tmp_path, json_mode):
    f = tmp_path / "legacy.py"
    f.write_text("# -*- coding: latin-1 -*-\n\ndef f():\n    return 1\n", encoding="latin-1")

    out = json.loads(code_replace_body_tool(
        path=str(f), symbol="f",
        new_body='def f():\n    return "größe"', dry_run=False,
    ))

    assert out.get("status") == "ok", out
    raw = f.read_bytes()
    assert b"\xf6" in raw, "latin-1-Byte fuer ö fehlt"
    assert _detect_source_encoding(raw) == "latin-1"
    assert "größe" in raw.decode("latin-1")


def test_reine_utf8_datei_bleibt_utf8():
    assert _detect_source_encoding("größe".encode()) == "utf-8"


def test_utf8_bom_wird_nicht_verdoppelt():
    raw = b"\xef\xbb\xbfdef f():\n    pass\n"
    assert _detect_source_encoding(raw) == "utf-8"


# ── A6: BOM zaehlt nicht als Einrueckung ───────────────────────────────────

def test_bom_datei_hat_einrueckung_null():
    src = b"\xef\xbb\xbfdef f():\n    pass\n"
    start_byte = src.index(b"def")
    start, indent = _expand_symbol_span(src, start_byte)
    assert indent == 0, "BOM-Bytes wurden als Einrueckung gezaehlt"
    # R43-P2 (A6): die Spanne beginnt hinter dem BOM. Mit 0 lag ein Einschub vor
    # dem BOM (`insert_before` verweigerte mit U+FEFF) und move/safe_delete
    # haetten es geloescht.
    assert start == 3
    assert src[start:start + 3] == b"def"


def test_eingeruecktes_symbol_bleibt_erkannt():
    src = b"class K:\n    def m(self):\n        pass\n"
    start_byte = src.index(b"def m")
    _start, indent = _expand_symbol_span(src, start_byte)
    assert indent == 4


# ── A7: flacher Methoden-Rumpf wird gehoben ────────────────────────────────

def test_flacher_methoden_rumpf_wird_eingerueckt(tmp_path, json_mode):
    f = tmp_path / "k.py"
    f.write_text("class K:\n    def m(self):\n        return 1\n", encoding="utf-8")

    out = json.loads(code_replace_body_tool(
        path=str(f), symbol="m",
        new_body="def m(self):\n    return 2", dry_run=False,
    ))

    assert out.get("status") == "ok", out
    text = f.read_text(encoding="utf-8")
    assert "    def m(self):" in text, text
    assert "        return 2" in text, text
    compile(text, "k.py", "exec")   # parst weiterhin


def test_bereits_korrekt_eingerueckter_rumpf_bleibt(tmp_path, json_mode):
    f = tmp_path / "k2.py"
    f.write_text("class K:\n    def m(self):\n        return 1\n", encoding="utf-8")

    out = json.loads(code_replace_body_tool(
        path=str(f), symbol="m",
        new_body="def m(self):\n        return 3", dry_run=False,
    ))
    assert out.get("status") == "ok", out
    assert "        return 3" in f.read_text(encoding="utf-8")


# ── A8: mehrzeiliger Rewrite in CRLF-Datei ─────────────────────────────────

def test_crlf_bleibt_crlf(tmp_path):
    f = tmp_path / "w.py"
    f.write_bytes(b"foo(a)\r\nx = 1\r\n")
    lines = f.read_bytes().decode().split("\n")
    rng = SimpleNamespace(start=SimpleNamespace(line=0, column=0), end=SimpleNamespace(line=0, column=6))

    ok = _apply_refactor_changes(
        [{"replacement": "new1()\nnew2()"}], [SimpleNamespace(range=lambda: rng)], lines, f, False,
    )

    assert ok is True
    raw = f.read_bytes()
    assert raw.count(b"\r\n") == 3, raw
    assert b"\n" not in raw.replace(b"\r\n", b""), "nackte LF-Zeilen in CRLF-Datei"


# ── A9: Fehler ist ein Fehler ──────────────────────────────────────────────

def test_refactor_fehler_wird_status_error(tmp_path, json_mode, monkeypatch):
    # Import im Testkoerper: die conftest raeumt sys.modules zwischen Tests, ein
    # Modul-Level-Import haelt sonst eine alte Kopie mit ungepatchtem Global.
    from code_intel.tools import refactor_extractor as rx

    f = tmp_path / "ro.py"
    f.write_text("def f():\n    return 1\n", encoding="utf-8")
    # Der Schreibpfad meldet Fehler als dict; vor dem Fix ging das durch fmt_ok.
    monkeypatch.setattr(rx, "_apply_refactor_changes", lambda *a, **k: {"error": "boom", "match_count": 1})

    out = json.loads(rx.code_refactor_tool(
        path=str(f), pattern="return $A", rewrite="return 2", dry_run=False,
    ))

    assert out.get("status") == "error", out
    assert "boom" in str(out.get("error", "")), out
