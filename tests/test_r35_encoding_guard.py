"""R35-W4: UTF-16/UTF-32 werden im Schreibpfad abgelehnt statt byteweise zerstoert.

Vorher: ``safe_delete`` auf einer UTF-16-Datei meldete ``status: ok`` und liess
94 Byte auf 12 Byte schrumpfen — die Offset-Map in ``_prepare_parse`` rechnet
``len(char.encode(encoding))``, und BOM-Codecs liefern pro Aufruf ein BOM.
"""
from __future__ import annotations

import json

import pytest

from code_intel._offsets import check_edit_encoding, write_source
from code_intel.tools.ast_edit_tools.insert import code_insert_before_tool
from code_intel.tools.ast_edit_tools.safe_delete import code_safe_delete_tool

SOURCE = "def a():\n    return 1\n\n\ndef b():\n    return 2\n"


def _payload(result):
    return json.loads(result)


def _utf16_file(tmp_path, name="m.py"):
    f = tmp_path / name
    f.write_bytes(SOURCE.encode("utf-16"))
    return f


# ── Guard direkt ──────────────────────────────────────────────────────

@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16_be", "utf-32", "UTF-16"])
def test_bom_codecs_are_rejected(encoding):
    problem = check_edit_encoding(encoding)
    assert problem is not None
    assert "not supported" in problem, problem


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "latin-1", "ascii", ""])
def test_usual_codecs_pass(encoding):
    assert check_edit_encoding(encoding) is None


def test_write_source_can_still_write_utf16(tmp_path):
    """Der Guard gehoert in die byteweise schneidenden Ops, nicht in write_source."""
    f = tmp_path / "m.py"
    f.write_bytes(SOURCE.encode("utf-16"))
    write_source(str(f), "def x():\n    return 3\n", "utf-16")
    assert f.read_bytes() == "def x():\n    return 3\n".encode("utf-16")


# ── Op-Pfad: Datei bleibt byte-identisch ──────────────────────────────

def test_safe_delete_refuses_utf16(tmp_path):
    f = _utf16_file(tmp_path)
    before = f.read_bytes()
    out = _payload(code_safe_delete_tool(str(f), symbol="a", force=True, dry_run=False))
    assert out.get("status") == "error", out
    assert "not supported" in str(out.get("error")), out
    assert f.read_bytes() == before


def test_insert_before_refuses_utf16(tmp_path):
    f = _utf16_file(tmp_path)
    before = f.read_bytes()
    out = _payload(code_insert_before_tool(
        str(f), symbol="a", code="def n():\n    return 0\n", dry_run=False))
    assert out.get("status") == "error", out
    assert "not supported" in str(out.get("error")), out
    assert f.read_bytes() == before


# ── Gegenprobe: UTF-8 unveraendert benutzbar ──────────────────────────

def test_utf8_insert_still_works(tmp_path):
    f = tmp_path / "m.py"
    f.write_text(SOURCE, encoding="utf-8")
    out = _payload(code_insert_before_tool(
        str(f), symbol="b", code="def n():\n    return 0\n", dry_run=False))
    assert out.get("status") == "ok", out
    text = f.read_text(encoding="utf-8")
    assert "def n():" in text
    assert text.count("def b():") == 1
