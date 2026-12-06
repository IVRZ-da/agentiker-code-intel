"""Regressionstests der Bughunt-Runde 32, Welle 1 (Schreibpfade).

Ein Test je Befund, jeweils gegen den im Hunt gemessenen Fall:
A1/A3/A6/A8 (Dekoratoren und Einrueckung), A2/A4 (Kodierung, Zeilenenden),
A9 (source == target), A13 (Kommentar als „Referenz"), A15 (unparsebares
Ergebnis), A16 (Naht), B1/B2 (latin-1 in Parser und Symbolsuche).
"""

from __future__ import annotations

import json
import py_compile

from code_intel.tools.ast_edit_tools.base import _find_symbol_in_ast
from code_intel.tools.ast_edit_tools.insert import (
    code_insert_after_tool,
    code_insert_before_tool,
)
from code_intel.tools.ast_edit_tools.move import code_move_tool
from code_intel.tools.migration import code_migration_tool
from code_intel.tools.ast_edit_tools.replace_body import code_replace_body_tool
from code_intel.tools.ast_edit_tools.safe_delete import code_safe_delete_tool


def _json(text: str) -> dict:
    return json.loads(text)


def _compiles(path) -> None:
    py_compile.compile(str(path), doraise=True)


LATIN1_PREFIX = "# -*- coding: latin-1 -*-\n"


# ---------------------------------------------------------------------------
# A1 / A3 — Insert-Position
# ---------------------------------------------------------------------------


def test_r32_w1_a1_insert_before_keeps_decorator_with_target(tmp_path):
    """R32-A1: der Einschub darf den Dekorator nicht vom Ziel wegreissen."""
    path = tmp_path / "a.py"
    path.write_text(
        "def deco(f):\n    return f\n\n\n@deco\ndef target():\n    return 1\n",
        encoding="utf-8",
    )

    out = _json(code_insert_before_tool(str(path), "target", "def neu():\n    return 0", dry_run=False))

    assert out["status"] == "ok"
    text = path.read_text(encoding="utf-8")
    assert "@deco\ndef target" in text
    assert text.index("def neu") < text.index("@deco")
    _compiles(path)


def test_r32_w1_a3_insert_before_method_keeps_indent(tmp_path):
    """R32-A3: ein Einschub vor eine Methode muss eingerueckt werden."""
    path = tmp_path / "a.py"
    path.write_text("class C:\n    def m(self):\n        return 1\n", encoding="utf-8")

    out = _json(code_insert_before_tool(str(path), "m", "def helper():\n    return 2", dry_run=False))

    assert out["status"] == "ok"
    assert out["indent"] == 4
    text = path.read_text(encoding="utf-8")
    assert "    def helper():\n        return 2\n" in text
    _compiles(path)


def test_r32_w1_insert_after_method_keeps_indent(tmp_path):
    """R32-A3 (Gegenstueck): insert_after setzt den Block auf Methodenebene."""
    path = tmp_path / "a.py"
    path.write_text("class C:\n    def m(self):\n        return 1\n", encoding="utf-8")

    out = _json(code_insert_after_tool(str(path), "m", "def danach():\n    return 2", dry_run=False))

    assert out["status"] == "ok"
    assert "    def danach():\n        return 2\n" in path.read_text(encoding="utf-8")
    _compiles(path)


# ---------------------------------------------------------------------------
# A2 / A4 — Kodierung und Zeilenenden
# ---------------------------------------------------------------------------


def test_r32_w1_a2_insert_before_preserves_latin1(tmp_path):
    """R32-A2: der Einschub laeuft in der Datei-Kodierung, nicht in UTF-8."""
    path = tmp_path / "legacy.py"
    path.write_bytes(
        (LATIN1_PREFIX + 'def gr\u00f6\u00dfe():\n    return 1\n').encode("latin-1")
    )

    out = _json(
        code_insert_before_tool(
            str(path), "gr\u00f6\u00dfe", "def zus\u00e4tzlich():\n    return 2", dry_run=False
        )
    )

    assert out["status"] == "ok"
    assert out["encoding"] == "latin-1"
    raw = path.read_bytes()
    # latin-1: jedes Zeichen genau ein Byte — keine UTF-8-Folge im Einschub
    assert b"\xc3\xa4" not in raw
    text = raw.decode("latin-1")
    assert "def zus\u00e4tzlich():" in text
    assert text.count("# -*- coding: latin-1 -*-") == 1
    _compiles(path)


def test_r32_w1_a4_insert_before_keeps_crlf(tmp_path):
    """R32-A4: eine CRLF-Datei bleibt CRLF."""
    path = tmp_path / "win.py"
    path.write_bytes(b"def target():\r\n    return 1\r\n")

    out = _json(code_insert_before_tool(str(path), "target", "def neu():\n    return 0", dry_run=False))

    assert out["status"] == "ok"
    raw = path.read_bytes()
    assert raw.count(b"\r\n") == 4
    assert raw.count(b"\n") - raw.count(b"\r\n") == 0


# ---------------------------------------------------------------------------
# A6 / A8 / A9 / A16 — move und safe_delete
# ---------------------------------------------------------------------------


def test_r32_w1_a6_move_takes_decorator_with_symbol(tmp_path):
    """R32-A6: der Dekorator wandert mit, die Quelle bleibt parsbar."""
    src = tmp_path / "src.py"
    dst = tmp_path / "dst.py"
    src.write_text(
        "def deco(f):\n    return f\n\n\n@deco\ndef ziel():\n    return 7\n",
        encoding="utf-8",
    )
    dst.write_text("def deco(f):\n    return f\n", encoding="utf-8")

    out = _json(code_move_tool(str(src), "ziel", str(dst), dry_run=False))

    assert out["status"] == "ok"
    src_text = src.read_text(encoding="utf-8")
    assert "@deco" not in src_text
    assert "def ziel" not in src_text
    dst_text = dst.read_text(encoding="utf-8")
    assert "@deco\ndef ziel" in dst_text
    _compiles(src)
    _compiles(dst)


def test_r32_w1_a8_safe_delete_removes_decorator(tmp_path):
    """R32-A8: keine Waise-@deco, keine stille Umdrehung der Folgefunktion."""
    path = tmp_path / "a.py"
    path.write_text(
        "def deco(f):\n    return f\n\n\n@deco\ndef weg():\n    return 3\n\n\ndef bleibt():\n    return 4\n",
        encoding="utf-8",
    )

    out = _json(code_safe_delete_tool(str(path), "weg", dry_run=False))

    assert out["status"] == "ok"
    text = path.read_text(encoding="utf-8")
    assert "@deco" not in text
    assert "def weg" not in text
    _compiles(path)


def test_r32_w1_a9_move_same_file_refused(tmp_path):
    """R32-A9: move auf dieselbe Datei darf nicht duplizieren."""
    path = tmp_path / "a.py"
    original = "def target():\n    return 1\n\n\ndef keep():\n    return 2\n"
    path.write_text(original, encoding="utf-8")

    out = _json(code_move_tool(str(path), "target", str(path), dry_run=False))

    assert out["status"] == "error"
    assert path.read_text(encoding="utf-8") == original


def test_r32_w1_a16_move_collapses_seam(tmp_path):
    """R32-A16: nach dem Move bleibt hoechstens eine Leerzeile in der Quelle."""
    src = tmp_path / "src.py"
    dst = tmp_path / "dst.py"
    src.write_text(
        "def keep():\n    return 1\n\n\n\ndef ziel():\n    return 2\n\n\n",
        encoding="utf-8",
    )
    dst.write_text("def keep2():\n    return 3\n", encoding="utf-8")

    out = _json(code_move_tool(str(src), "ziel", str(dst), dry_run=False))

    assert out["status"] == "ok"
    text = src.read_text(encoding="utf-8")
    assert "\n\n\n" not in text
    _compiles(src)


# ---------------------------------------------------------------------------
# A13 / A15 — Referenzbegriff und Parse-Schutz
# ---------------------------------------------------------------------------


def test_r32_w1_a13_comment_mention_is_not_reference(tmp_path):
    """R32-A13: eine Namensnennung im Kommentar blockiert die Loeschung nicht."""
    main = tmp_path / "main.py"
    other = tmp_path / "other.py"
    main.write_text("def weg():\n    return 1\n\n\ndef bleibt():\n    return 2\n", encoding="utf-8")
    other.write_text("# weg wird hier nur erwaehnt\ndef go():\n    return 3\n", encoding="utf-8")

    out = _json(code_safe_delete_tool(str(main), "weg", dry_run=False))

    assert out["status"] == "ok"
    assert out["external_references"] == 0
    assert "def weg" not in main.read_text(encoding="utf-8")


def test_r32_w1_a13_real_reference_still_blocks(tmp_path):
    """R32-A13: ein echter Aufruf blockiert weiterhin."""
    main = tmp_path / "main.py"
    other = tmp_path / "other.py"
    main.write_text("def weg():\n    return 1\n", encoding="utf-8")
    other.write_text("from main import weg\n\n\ndef go():\n    return weg()\n", encoding="utf-8")

    out = _json(code_safe_delete_tool(str(main), "weg", dry_run=False))

    assert out["status"] == "ok"
    assert out["safe"] is False
    assert out["references_found"] >= 1
    assert "def weg" in main.read_text(encoding="utf-8")


def test_r32_w1_a15_insert_refuses_unparseable_result(tmp_path):
    """R32-A15: ein Ergebnis, das nicht mehr parst, wird nicht geschrieben."""
    path = tmp_path / "a.py"
    original = "def target():\n    return 1\n"
    path.write_text(original, encoding="utf-8")

    out = _json(
        code_insert_before_tool(str(path), "target", "def neu():", dry_run=False, newline=False)
    )

    assert out["status"] == "error"
    assert "would not parse" in out["error"]
    assert path.read_text(encoding="utf-8") == original


# ---------------------------------------------------------------------------
# B1 / B2 — latin-1 in Parser und Symbolsuche
# ---------------------------------------------------------------------------


def test_r32_w1_b1_replace_body_in_latin1(tmp_path):
    """R32-B1: _syntax_error parst latin-1, statt eine legitime Ersetzung abzulehnen."""
    path = tmp_path / "legacy.py"
    path.write_bytes((LATIN1_PREFIX + "def gr\u00f6\u00dfe():\n    return 1\n").encode("latin-1"))

    out = _json(
        code_replace_body_tool(
            str(path), "gr\u00f6\u00dfe", "def gr\u00f6\u00dfe():\n    return 2", dry_run=False
        )
    )

    assert out["status"] == "ok"
    raw = path.read_bytes()
    assert b"\xc3" not in raw
    assert raw.decode("latin-1").endswith("    return 2\n")
    _compiles(path)


def test_r32_w1_b2_find_symbol_in_latin1(tmp_path):
    """R32-B2: das Symbol wird im Original gefunden, Offsets zeigen auf die Bytes."""
    path = tmp_path / "legacy.py"
    raw = (LATIN1_PREFIX + 'def gr\u00f6\u00dfe():\n    """Gr\u00f6\u00dfe in \u00b5m."""\n    return 1\n').encode("latin-1")
    path.write_bytes(raw)

    info = _find_symbol_in_ast(str(path), "gr\u00f6\u00dfe", "python")

    assert info is not None
    assert info["name"] == "gr\u00f6\u00dfe"
    assert raw[info["start_byte"]:info["start_byte"] + 4] == b"def "
    assert info["body"].startswith("def gr\u00f6\u00dfe")


# ---------------------------------------------------------------------------
# A10 / A11 / A12 — migration und format
# ---------------------------------------------------------------------------


def test_r32_w1_a10_migration_keeps_symlink(tmp_path):
    """R32-A10: ein Symlink im Baum wird uebersprungen, nicht ersetzt."""
    real = tmp_path / "real.py"
    real.write_text("wert = 1\n", encoding="utf-8")
    link = tmp_path / "link.py"
    link.symlink_to("real.py")

    out = _json(
        code_migration_tool(
            str(tmp_path),
            rules=[{"pattern": "wert = 1", "rewrite": "wert = 2", "file_glob": "*.py"}],
            dry_run=False,
        )
    )

    assert link.is_symlink(), "der Symlink muss ein Symlink bleiben"
    assert str(link) in out["skipped_symlinks"]
    assert real.read_text(encoding="utf-8") == "wert = 2\n"


def test_r32_w1_a12_migration_writes_backup(tmp_path):
    """R32-A12: eine angewandte Migration legt Sicherungen an."""
    (tmp_path / "a.py").write_text("wert = 1\n", encoding="utf-8")

    out = _json(
        code_migration_tool(
            str(tmp_path),
            rules=[{"pattern": "wert = 1", "rewrite": "wert = 2", "file_glob": "*.py"}],
            dry_run=False,
        )
    )

    assert out["status"] == "ok"
    assert out["backup_files"], "write_source(backup=True) muss eine Kopie melden"


def test_r32_w1_a11_format_without_formatter_is_error(tmp_path, monkeypatch):
    """R32-A11: kein Formatter ist ein Fehler, kein stilles ok."""
    import code_intel.lsp.tools_handler as handler

    path = tmp_path / "x.rs"
    path.write_text("fn main(){}\n", encoding="utf-8")

    class _NoManager:
        def get_bridge(self, *args, **kwargs):
            return None

    monkeypatch.setattr(handler, "get_lsp_manager", lambda: _NoManager())
    monkeypatch.setattr(handler, "_try_cli_formatter", lambda *a, **k: None)

    out = _json(handler.code_format_tool(str(path), language="rust", dry_run=True))

    assert out["status"] == "error"
    assert "No formatter available" in out["error"]
