"""R41 Welle 4, LSP/Analyse: F4 Windows-Pfade, F5 Fallback-Zeile, F8 Timeout,
F9 include_declaration, F10 Circuit-Reset, F11 Wortgrenze, F12 Spalte, B5 partial,
B8 create ohne newUri.
"""

from __future__ import annotations

import inspect
import json

import pytest

from code_intel._fmt import reset_output_mode, set_output_mode
from code_intel.lsp import heuristics
from code_intel.lsp.extra import actions, signatures


@pytest.fixture
def json_mode():
    tok = set_output_mode("json")
    try:
        yield
    finally:
        reset_output_mode(tok)


# ── F12: 1-basierte Spalte ────────────────────────────────────────────────

def test_resolve_character_aus_identifier(tmp_path):
    f = tmp_path / "a.py"
    f.write_text("    def foo():\n        pass\n", encoding="utf-8")
    # foo beginnt bei Index 8 (0-basiert) -> 1-basiert 9
    assert heuristics.resolve_character(str(f), 0, None) == 9


def test_resolve_character_explizit_gewinnt(tmp_path):
    f = tmp_path / "b.py"
    f.write_text("x = 1\n", encoding="utf-8")
    assert heuristics.resolve_character(str(f), 0, 5) == 5


# ── F11: Wortgrenze statt Substring ───────────────────────────────────────

def test_unused_import_trifft_nicht_die_falsche_zeile():
    diags = heuristics._build_unused_import_diags({"os"}, set(), set(), "from host import x\n")
    assert diags == [], diags


def test_unused_import_findet_die_richtige_zeile():
    diags = heuristics._build_unused_import_diags({"os"}, set(), set(), "x = 1\nimport os\n")
    assert len(diags) == 1
    assert diags[0]["range"]["start"]["line"] == 1


# ── F4: rg-Pfade mit Doppelpunkt ──────────────────────────────────────────

def test_rg_search_parst_windows_pfade(monkeypatch):
    import subprocess as sp

    class _Out:
        returncode = 0
        stdout = "C:\\proj\\a.py:12:text\n/a/b.py:3:foo()\n"

    monkeypatch.setattr(sp, "run", lambda *a, **k: _Out())

    refs = heuristics._rg_search("foo", "/a")

    by_file = {r["file"]: r for r in refs}
    assert by_file["C:\\proj\\a.py"]["line"] == 12
    assert by_file["/a/b.py"]["line"] == 3


# ── F5: AST-Fallback bekommt die 1-basierte Zeile ─────────────────────────

def test_type_fallback_nutzt_nicht_die_0_basierte_zeile(tmp_path):
    from code_intel.lsp.extra.definition import _ast_fallback_type_definition

    f = tmp_path / "t.py"
    f.write_text("def a() -> int:\n    pass\n\n\n\ndef b():\n    pass\n", encoding="utf-8")

    # Zeile 1 (1-basiert) liegt auf def a -> Treffer
    assert _ast_fallback_type_definition(f, 1)
    # Zeile 5 (1-basiert) liegt drei Zeilen darunter -> kein Treffer mehr
    assert _ast_fallback_type_definition(f, 5) == []


# ── F8: keine Antwort ist kein Cursor-Problem ─────────────────────────────

class _FakeSigBridge:
    command = "fake-lsp"
    root_uri = ""

    def __init__(self, result):
        self.result = result

    def ensure_initialized(self):
        return True

    def signature_help(self, *_a, **_k):
        return self.result


def test_signature_timeout_wird_als_timeout_gemeldet(tmp_path, json_mode, monkeypatch):
    f = tmp_path / "c.py"
    f.write_text("foo(1)\n", encoding="utf-8")

    class _Mgr:
        def get_bridge(self, lang, path):
            return _FakeSigBridge(None)

    monkeypatch.setattr(signatures, "get_lsp_manager", lambda: _Mgr())
    out = json.loads(signatures.code_signatures_tool(path=str(f), line=1, character=5))

    assert out.get("status") == "error", out
    assert "No response" in str(out.get("error", "")), out


# ── F10: Fehlerantwort beweist, dass der Server lebt ──────────────────────

def test_fehlerantwort_reset_den_timeout_zaehler():
    from code_intel.lsp.bridge.server import LSPBridge

    src = inspect.getsource(LSPBridge._send_request)
    err_block = src.split("if err is not None:", 1)[1].split("return None", 1)[0]
    assert "_consecutive_timeouts = 0" in err_block, "Fehlerzweig setzt den Zaehler nicht zurueck"


# ── F9: include_declaration ───────────────────────────────────────────────

def test_ast_references_ohne_deklaration(tmp_path, json_mode, monkeypatch):
    import subprocess as sp

    f = tmp_path / "refs.py"
    f.write_text("def foo():\n    pass\n\n\nfoo()\n", encoding="utf-8")

    class _Out:
        returncode = 0
        stdout = f"{f}:1:def foo():\n{f}:5:foo()\n"

    monkeypatch.setattr(sp, "run", lambda *a, **k: _Out())

    mit = json.loads(heuristics._ast_fallback_references(str(f), 1, 5, "python", True))
    ohne = json.loads(heuristics._ast_fallback_references(str(f), 1, 5, "python", False))

    assert mit.get("reference_count", 0) >= 2, mit
    assert ohne.get("reference_count", 0) == mit.get("reference_count") - 1, (mit, ohne)


# ── B5: partial schlaegt ok ───────────────────────────────────────────────

def test_partial_setzt_status(json_mode):
    from code_intel._fmt import fmt_ok

    out = json.loads(fmt_ok({"partial": True, "files_changed": 1}))
    assert out.get("status") == "partial", out


def test_ok_bleibt_ok(json_mode):
    from code_intel._fmt import fmt_ok

    assert json.loads(fmt_ok({"files_changed": 1})).get("status") == "ok"


# ── B8: create ohne newUri ────────────────────────────────────────────────

def test_create_ohne_newuri_ist_ein_fehler(tmp_path):
    out = actions._apply_resource_operation({"kind": "create"})
    assert "newUri" in out.get("status", ""), out
    assert out.get("file") != str(tmp_path)
