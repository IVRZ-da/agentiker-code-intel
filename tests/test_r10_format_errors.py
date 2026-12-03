"""R10-7/R10-8: ``code_format`` meldet Formatter-Fehler als Fehler und erhaelt CRLF.

Vorher kam ein ruff-Fehler als ``{"status": "ok", "error": "Failed to parse …"}``
zurueck — wer nur ``status`` liest, glaubte an eine Formatierung. Und ruff gibt
LF aus; bei einer CRLF-Datei wurde jede Zeile umgebaut.
"""

from __future__ import annotations

import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

pytestmark = pytest.mark.skipif(
    not __import__("shutil").which("ruff"), reason="ruff nicht installiert"
)


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


class TestFormatterErrors:
    def test_syntax_error_is_an_error(self, dispatch, tmp_path):
        path = tmp_path / "broken.py"
        path.write_text("def f(:\n    pass\n")

        out = json.loads(dispatch["code_edit"]({
            "op": "format", "path": str(path), "dry_run": False,
        }))

        assert out["status"] == "error", out
        assert "format" in out["error"].lower() or "ruff" in out["error"].lower()
        assert path.read_text() == "def f(:\n    pass\n", "Datei darf unveraendert bleiben"

    def test_clean_file_stays_ok(self, dispatch, tmp_path):
        path = tmp_path / "clean.py"
        path.write_text("def f():\n    return 1\n")

        out = json.loads(dispatch["code_edit"]({
            "op": "format", "path": str(path), "dry_run": True,
        }))

        assert out["status"] == "ok", out


class TestLineEndings:
    def test_crlf_survives_formatting(self, dispatch, tmp_path):
        path = tmp_path / "win.py"
        path.write_bytes(b"def f(a):\r\n    return a+1\r\n")

        out = json.loads(dispatch["code_edit"]({
            "op": "format", "path": str(path), "dry_run": False,
        }))

        assert out["status"] == "ok", out
        raw = path.read_bytes()
        assert raw.count(b"\r\n") == 2, raw
        assert raw.count(b"\n") == raw.count(b"\r\n"), "LF-only Zeilen entstanden"
        assert b"a + 1" in raw or b"a+1" in raw

    def test_lf_stays_lf(self, dispatch, tmp_path):
        path = tmp_path / "unix.py"
        path.write_bytes(b"def f(a):\n    return a+1\n")

        out = json.loads(dispatch["code_edit"]({
            "op": "format", "path": str(path), "dry_run": False,
        }))

        assert out["status"] == "ok", out
        assert b"\r\n" not in path.read_bytes()
