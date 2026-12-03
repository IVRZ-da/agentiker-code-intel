"""R10-1: Die drei AST-Schreibpfade erhalten Kodierung und Zeilenenden.

Vorher lasen ``code_refactor`` (tools/pattern.py), der Text-Fallback von
``code_batch_refactor`` (tools/batch.py) und ``code_migration``
(tools/migration.py) mit ``errors="replace"`` und schrieben unbedingt UTF-8
zurueck. Aus einer latin-1-Datei wurde still ``gr<U+FFFD><U+FFFD>e``, aus CRLF
wurde LF — jeweils mit ``status: ok``.
"""

from __future__ import annotations

import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

PLUGIN = "/home/jo/.hermes/plugins/code_intel"


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


def _ok(out):
    data = json.loads(out)
    assert data.get("status") in ("ok", None), data.get("error")
    return data


class TestRefactor:
    def test_refactor_keeps_latin1(self, dispatch, tmp_path):
        path = tmp_path / "legacy.py"
        path.write_bytes("# gr\u00fc\u00dfe\ndef foo():\n    return 1\n".encode("latin-1"))

        _ok(dispatch["code_edit"]({
            "op": "refactor", "path": str(path),
            "pattern": "return 1", "rewrite": "return 7", "dry_run": False,
        }))

        raw = path.read_bytes()
        assert b"gr\xfc\xdfe" in raw, "latin-1 wurde transkodiert"
        assert b"\xef\xbf\xbd" not in raw, "U+FFFD in der Datei"
        assert b"return 7" in raw

    def test_refactor_keeps_crlf(self, dispatch, tmp_path):
        path = tmp_path / "win.py"
        path.write_bytes(b"def calc(a):\r\n    return a + 1\r\n")

        _ok(dispatch["code_edit"]({
            "op": "refactor", "path": str(path),
            "pattern": "return a + 1", "rewrite": "return a + 2", "dry_run": False,
        }))

        assert path.read_bytes() == b"def calc(a):\r\n    return a + 2\r\n"

    def test_refactor_directory_mode_keeps_latin1(self, dispatch, tmp_path):
        (tmp_path / "legacy.py").write_bytes(
            "# gr\u00fc\u00dfe\ndef foo():\n    return 1\n".encode("latin-1")
        )

        _ok(dispatch["code_edit"]({
            "op": "refactor", "path": str(tmp_path),
            "pattern": "return 1", "rewrite": "return 7", "dry_run": False,
        }))

        raw = (tmp_path / "legacy.py").read_bytes()
        assert b"gr\xfc\xdfe" in raw
        assert b"\xef\xbf\xbd" not in raw


class TestMigration:
    def test_migration_keeps_latin1(self, dispatch, tmp_path):
        path = tmp_path / "legacy.py"
        path.write_bytes("# gr\u00fc\u00dfe\ndef foo():\n    return 1\n".encode("latin-1"))

        _ok(dispatch["code_edit"]({
            "op": "migration", "path": str(tmp_path),
            "rules": [{"pattern": "return 1", "rewrite": "return 7", "name": "r1",
                       "file_glob": "**/*.py", "language": "python"}],
            "dry_run": False,
        }))

        raw = path.read_bytes()
        assert b"gr\xfc\xdfe" in raw
        assert b"\xef\xbf\xbd" not in raw
        assert b"return 7" in raw


class TestBatchFallback:
    def test_batch_fallback_keeps_latin1(self, dispatch, tmp_path, monkeypatch):
        # ast-grep per Prozess-Schalter abschalten -> der Text-Fallback schreibt.
        # Frueher per monkeypatch.setattr(batch_mod, "_find_ast_grep", ...): der
        # Attribut-Patch greift unter xdist nicht, der Test lief dann in den
        # ast-grep-Pfad und war runnerabhaengig (Bughunt Runde 11, R11-12).
        monkeypatch.setenv("CODE_INTEL_NO_AST_GREP", "1")
        path = tmp_path / "legacy.py"
        path.write_bytes("# gr\u00fc\u00dfe\ndef foo():\n    return 1\n".encode("latin-1"))

        _ok(dispatch["code_edit"]({
            "op": "batch_refactor", "path": str(tmp_path),
            "pattern": "return 1", "rewrite": "return 7",
            "file_glob": "**/*.py", "language": "python",
            "dry_run": False,
        }))

        raw = path.read_bytes()
        assert b"gr\xfc\xdfe" in raw, "Fallback hat transkodiert"
        assert b"\xef\xbf\xbd" not in raw
        assert b"return 7" in raw
