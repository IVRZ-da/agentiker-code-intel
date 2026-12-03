"""R10-5: Ein UTF-8-BOM darf beim Rename nicht doppelt in der Datei landen.

Vorher las ``open_document`` (lsp/bridge/server.py) den Text mit
``read_text("utf-8")`` — das BOM blieb als U+FEFF-Zeichen im Text, jede Spalte in
Zeile 0 war um eins verschoben, und pyright antwortete mit einem Volltext-Edit,
dessen ``newText`` das Zeichen enthielt. ``write_source(..., "utf-8-sig")`` setzte
ein zweites BOM davor: die Datei war danach nicht mehr kompilierbar.
"""

from __future__ import annotations

import json
import py_compile
import sys
import threading

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

BOM = b"\xef\xbb\xbf"


def _bom_count(raw: bytes) -> int:
    return raw.count(BOM)


class TestApplyEditsByFile:
    def test_full_document_edit_does_not_double_the_bom(self, tmp_path):
        """pyright liefert bei einem BOM-Dokument den ganzen Text als Edit."""
        from code_intel.lsp.bridge.server import _apply_edits_by_file

        path = tmp_path / "mod.py"
        path.write_bytes(BOM + b"def alt():\r\n    return 1\r\n")

        new_text = "\ufeffdef neu():\r\n    return 1\r\n"
        result = _apply_edits_by_file({
            str(path): [{
                "range": {
                    "start": {"line": 0, "character": 0},
                    "end": {"line": 2, "character": 0},
                },
                "newText": new_text,
            }],
        })

        assert result[0]["status"] == "ok"
        raw = path.read_bytes()
        assert _bom_count(raw) == 1, raw[:12]
        assert raw.startswith(BOM + b"def neu")

    def test_range_edit_keeps_bom_and_crlf(self, tmp_path):
        from code_intel.lsp.bridge.server import _apply_edits_by_file

        path = tmp_path / "mod.py"
        path.write_bytes(BOM + b"def alt():\r\n    return 1\r\n")

        result = _apply_edits_by_file({
            str(path): [{
                "range": {
                    "start": {"line": 0, "character": 4},
                    "end": {"line": 0, "character": 7},
                },
                "newText": "neu",
            }],
        })

        assert result[0]["status"] == "ok"
        raw = path.read_bytes()
        assert _bom_count(raw) == 1
        assert raw == BOM + b"def neu():\r\n    return 1\r\n"


class TestOpenDocumentSendsCleanText:
    def _fake_bridge(self):
        from code_intel.lsp.bridge.server import LSPBridge

        class _Fake(LSPBridge):
            def __init__(self):  # noqa: D401 - bewusst ohne Server
                self._lock = threading.RLock()
                self._closing_uris = {}
                self._open_documents = set()
                self._document_versions = {}
                self._document_stamps = {}
                self._reconcile_close_uris = {}
                self.sent = []
                self.language_id = "python"
                self.command = "fake"

            def _send_notification(self, method, params):
                self.sent.append((method, params))

        return _Fake()

    def test_bom_is_stripped_before_didOpen(self, tmp_path):
        path = tmp_path / "mod.py"
        path.write_bytes(BOM + b"def alt():\n    return 1\n")

        bridge = self._fake_bridge()
        bridge.open_document(str(path))

        texts = [
            p["textDocument"].get("text", "")
            for _, p in bridge.sent
            if "textDocument" in p and isinstance(p.get("textDocument"), dict)
        ]
        assert texts, "kein didOpen gesendet"
        assert not any(t.startswith("\ufeff") for t in texts), "BOM ging an den Server"

    def test_latin1_is_not_transcoded_before_didOpen(self, tmp_path):
        path = tmp_path / "legacy.py"
        path.write_bytes("# gr\u00fc\u00dfe\ndef alt():\n    return 1\n".encode("latin-1"))

        bridge = self._fake_bridge()
        bridge.open_document(str(path))

        texts = [
            p["textDocument"].get("text", "")
            for _, p in bridge.sent
            if "textDocument" in p and isinstance(p.get("textDocument"), dict)
        ]
        assert texts
        assert "\ufffd" not in texts[0], "U+FFFD ging an den Server"
        assert "gr\u00fc\u00dfe" in texts[0]


class TestEndToEnd:
    def test_rename_keeps_single_bom(self, tmp_path):
        """Ohne verfuegbare LSP-Bridge wird uebersprungen."""
        import code_intel
        from code_intel import namespaces as ns
        from code_intel.lsp_bridge import register_lsp_tools

        catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
        handler = {s["name"]: s["handler"] for s in ns.build_tool_specs(catalog)}["code_edit"]

        path = tmp_path / "mod.py"
        path.write_bytes(BOM + b"def alt():\r\n    return 1\r\n\r\n\r\ndef ruf():\r\n    return alt()\r\n")

        out = json.loads(handler({
            "op": "rename", "path": str(path), "line": 1,
            "new_name": "neu", "dry_run": False,
        }))
        if out.get("error"):
            pytest.skip(f"keine LSP-Bridge: {out['error']}")

        raw = path.read_bytes()
        assert _bom_count(raw) == 1, raw[:14]
        assert b"def neu" in raw
        py_compile.compile(str(path), doraise=True)
