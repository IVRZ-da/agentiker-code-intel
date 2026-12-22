"""R35-S: Sammelbefund der Tiefenanalyse (P2/P3), soweit in 0.6.96 behoben.

- R35-W5 insert_* auf UTF-8-BOM-Dateien: "Refused, result would not parse"
- R35-W8 Shebang galt als Symbolkommentar (insert schob Code darueber,
  safe_delete loeschte sie)
- R35-L3 Supertypes nannten die Zeile des Kindes
- R35-L6 implementations: "Path not found" fuer eine existierende Datei
- R35-L7 _location_to_dict erfand eine Location ohne uri
- R35-L9 inlay_hints vertauschte Pfad- und Sprachmeldung
- R35-L10 signatures: "No LSP bridge for None"
- R35-L14/R35-L11 `line=0` erreichte sieben LSP-Ops als -1
- R35-L16 diagnostics-Ranges waren 0-basiert
- R35-L18 Subtypes-Scan ohne Cap
- R35-W9 migration: Schreibfehler blieben `status: ok`
- R35-W10 Backup-Fehler war stumm
"""
from __future__ import annotations

import json
import logging

import pytest

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path

SHEBANG_FILE = '#!/usr/bin/env python3\n"""Doc."""\n\n\ndef alpha():\n    return 1\n'
BOM_FILE = "def alpha():\n    return 1\n\n\ndef beta():\n    return 2\n"


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


# ── W5: BOM-Dateien ───────────────────────────────────────────────────

class TestBomFile:
    def test_insert_before_keeps_single_bom_and_parses(self, tmp_path):
        from code_intel.tools.ast_edit_tools.insert import code_insert_before_tool

        f = tmp_path / "m.py"
        f.write_bytes(b"\xef\xbb\xbf" + BOM_FILE.encode("utf-8"))
        out = json.loads(
            code_insert_before_tool(str(f), "beta", "def gamma():\n    return 3\n", dry_run=False)
        )
        assert out["status"] == "ok", out
        raw = f.read_bytes()
        assert raw.startswith(b"\xef\xbb\xbf")
        assert raw.count(b"\xef\xbb\xbf") == 1, "zweites BOM in der Dateimitte"
        import ast

        ast.parse(raw.decode("utf-8-sig"))

    def test_insert_after_keeps_single_bom(self, tmp_path):
        from code_intel.tools.ast_edit_tools.insert import code_insert_after_tool

        f = tmp_path / "m.py"
        f.write_bytes(b"\xef\xbb\xbf" + BOM_FILE.encode("utf-8"))
        out = json.loads(
            code_insert_after_tool(str(f), "beta", "def delta():\n    return 4\n", dry_run=False)
        )
        assert out["status"] == "ok", out
        assert f.read_bytes().count(b"\xef\xbb\xbf") == 1


# ── W8: Shebang ───────────────────────────────────────────────────────

class TestShebang:
    def test_insert_before_stays_below_the_shebang(self, tmp_path):
        from code_intel.tools.ast_edit_tools.insert import code_insert_before_tool

        f = tmp_path / "s.py"
        f.write_text(SHEBANG_FILE)
        out = json.loads(
            code_insert_before_tool(str(f), "alpha", "def zero():\n    return 0\n", dry_run=False)
        )
        assert out["status"] == "ok", out
        text = f.read_text()
        assert text.startswith("#!/usr/bin/env python3"), text[:80]

    def test_safe_delete_does_not_swallow_the_shebang(self, tmp_path):
        from code_intel.tools.ast_edit_tools.safe_delete import code_safe_delete_tool

        f = tmp_path / "s.py"
        f.write_text(SHEBANG_FILE)
        out = json.loads(code_safe_delete_tool(str(f), "alpha", dry_run=False))
        assert out["status"] == "ok", out
        text = f.read_text()
        assert text.startswith("#!/usr/bin/env python3")
        assert "def alpha" not in text


# ── L16: diagnostics 1-basiert ────────────────────────────────────────

class TestDiagnosticsOneBased:
    def test_syntax_error_on_line_two_is_reported_as_line_two(self, tmp_path):
        from code_intel.lsp.heuristics import _ast_fallback_diagnostics

        f = tmp_path / "bad.py"
        f.write_text("x = 1\ndef broken(:\n    pass\n")
        out = json.loads(_ast_fallback_diagnostics(str(f), "python"))
        entry = out["diagnostics"][0]
        assert entry["range"]["start"]["line"] == 2, entry
        assert entry["line"] == 2
        assert entry["line_base"] == "1-based"

    def test_lsp_style_entry_is_shifted(self):
        from code_intel.lsp.heuristics import one_based_diagnostics

        raw = [{"severity": 1, "message": "m", "range": {"start": {"line": 0, "character": 3},
                                                          "end": {"line": 0, "character": 5}}}]
        fixed = one_based_diagnostics(raw)[0]
        assert fixed["range"]["start"]["line"] == 1
        assert fixed["range"]["end"]["line"] == 1
        assert raw[0]["range"]["start"]["line"] == 0  # Eingabe unveraendert


# ── L7: Location ohne uri ─────────────────────────────────────────────

class TestLocationWithoutUri:
    def test_missing_uri_is_named_not_invented(self):
        from code_intel.lsp.bridge.pool import _location_to_dict

        out = _location_to_dict({})
        assert out["path"] is None
        assert out["line"] is None
        assert "error" in out

    def test_normal_location_still_works(self, tmp_path):
        from code_intel.lsp.bridge.pool import _location_to_dict

        f = tmp_path / "m.py"
        f.write_text("a = 1\n")
        out = _location_to_dict({
            "uri": f.as_uri(),
            "range": {"start": {"line": 0, "character": 0}, "end": {"line": 0, "character": 1}},
        })
        assert out["path"] == str(f)
        assert out["line"] == 1


# ── L10: signatures-Meldung ───────────────────────────────────────────

class TestSignatureMessages:
    def test_unknown_language_is_named(self, tmp_path):
        from code_intel.lsp.extra.signatures import code_signatures_tool

        f = tmp_path / "notes.unknownext"
        f.write_text("hello\n")
        out = json.loads(code_signatures_tool(str(f), 1))
        assert out["status"] == "error", out
        assert "None" not in out["error"]
        assert "detect language" in out["error"].lower()


# ── L14/L11: line-Guard fuer die sieben Ops ───────────────────────────
# Hinweis Ops-Diaet 0.6.162: linked_editing und selection_range sind aus dem
# Dispatcher-Schema entfernt (editor-only) und werden hier nicht mehr geprueft.

class TestLineGuard:
    @pytest.mark.parametrize("op", [
        "implementations", "type_definition",
        "prepare_rename", "completion", "signatures",
    ])
    def test_zero_line_is_rejected_before_the_server(self, dispatch, tmp_path, op):
        f = tmp_path / "m.py"
        f.write_text(BOM_FILE)
        out = json.loads(dispatch["code_lsp"]({"op": op, "path": str(f), "line": 0}))
        assert out["status"] == "error", out
        assert "1-based" in json.dumps(out)


# ── L3: Supertypes-Zeile ──────────────────────────────────────────────

class TestSupertypeLine:
    def test_line_points_at_the_parent_declaration(self, tmp_path):
        from code_intel.tools.type_hierarchy import _ast_type_hierarchy_supertypes

        f = tmp_path / "m.py"
        f.write_text("class Base:\n    pass\n\n\nclass Child(Base):\n    pass\n")
        out = _ast_type_hierarchy_supertypes(str(f), 5)
        assert out, "Supertypes fuer Child(Base) erwartet"
        assert out[0]["name"] == "Base"
        assert out[0]["line"] == 1, out  # Deklaration von Base, nicht die von Child (5)


# ── L18: Scan-Cap ─────────────────────────────────────────────────────

def test_subtype_scan_is_capped():
    from code_intel.tools import type_hierarchy as th

    assert th._SUBTYPE_SCAN_MAX_FILES <= 5000
    assert th._SUBTYPE_SCAN_TIME_S <= 5.0


# ── W9: migration-Schreibfehler ───────────────────────────────────────

class TestMigrationWriteErrors:
    def test_write_error_makes_the_report_partial(self, tmp_path, monkeypatch):
        from code_intel.tools import migration

        (tmp_path / "m.py").write_text("print('old')\n")

        def _boom(*args, **kwargs):
            raise OSError("disk full")

        monkeypatch.setattr(migration, "write_source", _boom)
        rules = [{
            "name": "print-old",
            "pattern": "print('old')",
            "rewrite": "print('new')",
            "file_glob": "**/*.py",
        }]
        out = json.loads(
            migration.code_migration_tool(path=str(tmp_path), rules=rules, dry_run=False)
        )
        assert out["status"] == "partial", out
        assert out["file_errors"] >= 1, out


# ── W10: Backup-Fehler sichtbar ───────────────────────────────────────

def test_failed_backup_warns_instead_of_silence(tmp_path, monkeypatch, caplog):
    from code_intel import _offsets

    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    monkeypatch.setenv("CODE_INTEL_BACKUP_DIR", str(blocker / "backups"))

    f = tmp_path / "m.py"
    f.write_text("a = 1\n")
    with caplog.at_level(logging.WARNING, logger="agentiker_code_intel"):
        assert _offsets.backup_file(str(f)) is None
    assert any("backup" in rec.message for rec in caplog.records), [r.message for r in caplog.records]
