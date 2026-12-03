"""R19: Regressionstests fuer Bughunt Runde 19.

Jeder Test schlaegt gegen 0.6.73 fehl:

* ``abstract class``/``namespace`` fehlten in der Symbol-Liste (TS-Knotentypen)
* UTF-8-BOM blieb in ``signature`` stehen
* ``replace_body`` schrieb syntaktisch kaputten Code mit ``status: ok``
* ``rename`` akzeptierte einen belegten Zielnamen (zwei Definitionen)
* ``rename`` folgte einem Symlink und schrieb ausserhalb des Repos
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

PLUGIN = Path("/home/jo/.hermes/plugins/code_intel")
TARGET = str(PLUGIN / "namespaces.py")


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


# ── R19-04: abstract class / namespace ──────────────────────────────


def test_ts_abstract_class_wird_erkannt():
    from code_intel.tools.symbols_extractor import extract_symbols

    src = b"export abstract class Base { abstract render(): void; }\n"
    names = [s["name"] for s in extract_symbols(src, "typescript")]
    assert "Base" in names


def test_ts_abstract_class_ohne_export_wird_erkannt():
    from code_intel.tools.symbols_extractor import extract_symbols

    src = b"abstract class Solo { }\n"
    names = [s["name"] for s in extract_symbols(src, "typescript")]
    assert "Solo" in names


def test_ts_namespace_wird_erkannt():
    from code_intel.tools.symbols_extractor import extract_symbols

    src = b"export namespace NS { export const a = 1; }\n"
    names = [s["name"] for s in extract_symbols(src, "typescript")]
    assert "NS" in names


# ── R19-08: BOM in der Signatur ─────────────────────────────────────


def test_bom_verschwindet_aus_der_signatur():
    from code_intel.tools.symbols_extractor import extract_symbols

    src = "\ufeffdef bom_fn():\n    return 1\n".encode("utf-8")
    syms = extract_symbols(src, "python")
    assert syms, "Symbol nicht gefunden"
    assert not syms[0]["signature"].startswith("\ufeff")
    assert syms[0]["signature"].startswith("def bom_fn")


# ── R19-05: replace_body schreibt keinen kaputten Code ──────────────


def test_replace_body_lehnt_unparsebares_ergebnis_ab(tmp_path, dispatch):
    f = tmp_path / "r.py"
    original = "class K:\n    def m(self):\n        return 1\n"
    f.write_text(original, encoding="utf-8")

    out = json.loads(dispatch["code_edit"]({
        "op": "replace_body", "path": str(f), "symbol": "m",
        "new_body": "        return 42\n        extra = 1",   # nur der Rumpf
        "dry_run": False,
    }))
    assert out["status"] == "error"
    assert "parse" in out["error"].lower()
    assert f.read_text(encoding="utf-8") == original, "Datei wurde trotzdem geschrieben"


def test_replace_body_akzeptiert_vollstaendige_definition(tmp_path, dispatch):
    f = tmp_path / "ok.py"
    f.write_text("class K:\n    def m(self):\n        return 1\n", encoding="utf-8")

    # Die Einrueckung der ersten Zeile steht schon im Prefix (der Austausch
    # beginnt am ``def``-Token); Folgezeilen bringt new_body mit.
    out = json.loads(dispatch["code_edit"]({
        "op": "replace_body", "path": str(f), "symbol": "m",
        "new_body": "def m(self):\n        return 42\n",
        "dry_run": False,
    }))
    assert out["status"] == "ok", out
    assert "return 42" in f.read_text(encoding="utf-8")


# ── R19-01: belegter Zielname ───────────────────────────────────────


def test_rename_conflict_wird_erkannt(tmp_path):
    from code_intel.lsp.tools_handler import _rename_conflicts

    f = tmp_path / "c.py"
    f.write_text("def a():\n    return 1\n\ndef b():\n    return 2\n", encoding="utf-8")
    conflicts = _rename_conflicts({str(f): []}, "b", "a")
    assert str(f) in conflicts
    assert conflicts[str(f)][0]["line"] == 4


def test_rename_freier_name_ist_kein_konflikt(tmp_path):
    from code_intel.lsp.tools_handler import _rename_conflicts

    f = tmp_path / "c.py"
    f.write_text("def a():\n    return 1\n", encoding="utf-8")
    assert _rename_conflicts({str(f): []}, "fresh_name", "a") == {}


# ── R19-02: Symlink als Rename-Ziel ─────────────────────────────────


def test_rename_lehnt_symlink_ab_und_schreibt_nicht(tmp_path):
    from code_intel.lsp.tools_handler import code_rename_tool

    outside = tmp_path / "outside.py"
    outside.write_text("def outside_sym():\n    return 7\n", encoding="utf-8")
    link = tmp_path / "link.py"
    os.symlink(outside, link)

    out = json.loads(code_rename_tool(
        path=str(link), symbol="outside_sym", new_name="hacked", dry_run=False,
    ))
    assert out["status"] == "error"
    assert "symlink" in out["error"].lower()
    assert outside.read_text(encoding="utf-8") == "def outside_sym():\n    return 7\n"


def test_rename_ohne_lsp_liefert_error_status(tmp_path, monkeypatch):
    """R19-10: vorher status: ok mit error-Feld."""
    from code_intel.lsp import tools_handler as th

    f = tmp_path / "n.py"
    f.write_text("def q():\n    return 1\n", encoding="utf-8")

    class _Manager:
        def get_bridge(self, lang, path):  # noqa: D401 — bewusst kein LSP
            return None

    monkeypatch.setattr(th, "get_lsp_manager", lambda: _Manager())
    out = json.loads(th.code_rename_tool(path=str(f), symbol="q", new_name="z", dry_run=True))
    assert out["status"] == "error"
    assert f.read_text(encoding="utf-8") == "def q():\n    return 1\n"
