"""R35-W6: detect_encoding respektiert den PEP-263-Cookie.

Vorher entschied nur die Byte-Heuristik (BOM / UTF-8-Dekodierbarkeit). Eine
ASCII-only Datei mit ``# -*- coding: latin-1 -*-`` galt damit als UTF-8; ``move``
schrieb UTF-8-Bytes hinein, Python las die Datei laut Cookie als latin-1 —
Mojibake im ausgelieferten Code, ohne Warnung und ohne py_compile-Fehler.
"""
from __future__ import annotations

import codecs
import json

from code_intel._offsets import _cookie_encoding, detect_encoding
from code_intel.tools.ast_edit_tools.move import code_move_tool


def _payload(result):
    return json.loads(result)


# ── Erkennung ─────────────────────────────────────────────────────────

def test_cookie_is_honoured():
    raw = b"# -*- coding: latin-1 -*-\nX = 1\n"
    assert detect_encoding(raw) == "latin-1"


def test_cookie_on_second_line_after_shebang():
    raw = b"#!/usr/bin/env python3\n# coding: latin-1\nX = 1\n"
    assert detect_encoding(raw) == "latin-1"


def test_utf8_cookie_stays_utf8():
    raw = "# -*- coding: utf-8 -*-\nX = 'ä'\n".encode("utf-8")
    assert detect_encoding(raw) == "utf-8"


def test_no_cookie_ascii_is_utf8():
    assert detect_encoding(b"X = 1\n") == "utf-8"


def test_bom_beats_cookie():
    raw = codecs.BOM_UTF8 + b"# -*- coding: latin-1 -*-\nX = 1\n"
    assert detect_encoding(raw) == "utf-8-sig"


def test_utf16_bom_beats_cookie():
    raw = "# -*- coding: ascii -*-\nX = 1\n".encode("utf-16")
    assert detect_encoding(raw) == "utf-16"


def test_cookie_is_ignored_when_content_does_not_fit():
    # Cookie sagt ascii, Inhalt ist UTF-8 — nicht raten, Byte-Heuristik gewinnt.
    raw = "# -*- coding: ascii -*-\nX = 'ä'\n".encode("utf-8")
    assert detect_encoding(raw) == "utf-8"


def test_unknown_cookie_falls_through():
    raw = b"# -*- coding: no-such-codec -*-\nX = 1\n"
    assert detect_encoding(raw) == "utf-8"


def test_cookie_helper_returns_none_without_cookie():
    assert _cookie_encoding(b"X = 1\n") is None


# ── Wirkung im move-Pfad ──────────────────────────────────────────────

def test_move_into_latin1_cookie_file_reports_instead_of_mojibake(tmp_path):
    src = tmp_path / "src.py"
    tgt = tmp_path / "tgt.py"
    src.write_text('def pfeil():\n    """Zeigt → rechts."""\n    return 1\n', encoding="utf-8")
    tgt.write_bytes(b"# -*- coding: latin-1 -*-\nX = 1\n")

    out = _payload(code_move_tool(str(src), "pfeil", str(tgt), dry_run=False))
    assert out.get("status") == "error", out
    assert "latin" in out.get("error", "").lower() or "iso8859" in out.get("error", "").lower(), out
    # Nichts geschrieben, keine Mojibake-Bytes.
    assert tgt.read_bytes() == b"# -*- coding: latin-1 -*-\nX = 1\n"
    assert "pfeil" in src.read_text(encoding="utf-8")


def test_move_ascii_symbol_into_latin1_cookie_file_keeps_cookie(tmp_path):
    src = tmp_path / "src.py"
    tgt = tmp_path / "tgt.py"
    src.write_text("def plain(x):\n    return x + 1\n", encoding="utf-8")
    tgt.write_bytes(b"# -*- coding: latin-1 -*-\nX = 1\n")

    out = _payload(code_move_tool(str(src), "plain", str(tgt), dry_run=False))
    assert out.get("status") == "ok", out
    written = tgt.read_bytes()
    assert written.startswith(b"# -*- coding: latin-1 -*-")
    assert b"def plain" in written
    # Reines ASCII: keine UTF-8-Multibyte-Sequenzen in einer latin-1-Datei.
    assert all(byte < 0x80 for byte in written)
