"""R10-A10/D5: BOM bei UTF-16 und JSON-Envelope fuer call_hierarchy.

A10: ``detect_encoding`` lieferte ``utf-16-le``; dieser Codec laesst das BOM als
U+FEFF im Text, und der naechste Edit schob es in die Dateimitte. Die
Basis-Codecs ``utf-16``/``utf-32`` entfernen bzw. setzen das BOM korrekt.

D5: ``call_hierarchy`` war das einzige Op der Gruppe ohne Envelope — Prosa in
beiden Modi, ``json.loads`` scheiterte.
"""

from __future__ import annotations

import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


class TestUtf16Bom:
    def test_detect_encoding_returns_base_codec(self, tmp_path):
        from code_intel._offsets import detect_encoding

        raw = "def a():\n    return 1\n".encode("utf-16")
        assert detect_encoding(raw) == "utf-16", detect_encoding(raw)

    def test_read_source_has_no_bom_character(self, tmp_path):
        from code_intel._offsets import read_source

        p = tmp_path / "w.py"
        p.write_bytes("def a():\n    return 1\n".encode("utf-16"))
        text, enc = read_source(p)

        assert not text.startswith("\ufeff"), repr(text[:10])
        assert enc == "utf-16"

    def test_edit_in_line_zero_keeps_bom_at_start(self, tmp_path):
        from code_intel._offsets import read_source, write_source

        path = tmp_path / "w.py"
        path.write_bytes("def a():\n    return 1\n".encode("utf-16"))

        text, encoding = read_source(path)
        write_source(path, "# hi\n" + text, encoding)

        raw = path.read_bytes()
        assert raw.startswith(b"\xff\xfe"), raw[:8]
        assert raw.count(b"\xff\xfe") == 1, "BOM doppelt oder verschoben"
        assert "# hi".encode("utf-16-le") in raw
        # Kontrolle: die Datei ist weiter mit demselben Codec lesbar
        assert raw.decode("utf-16").startswith("# hi")


class TestCallHierarchyEnvelope:
    def test_json_mode_returns_parseable_json(self, dispatch, tmp_path, monkeypatch):
        from code_intel.lsp import call_hierarchy as ch

        target = tmp_path / "a.py"
        target.write_text("def alpha():\n    return 1\n")

        class FakeBridge:
            def ensure_initialized(self):
                return True

            def incoming_calls(self, *a, **kw):
                return []

            def outgoing_calls(self, *a, **kw):
                return []

        class FakeManager:
            def get_bridge(self, lang, path):
                return FakeBridge()

        monkeypatch.setattr(ch, "get_lsp_manager", lambda: FakeManager())

        out = dispatch["code_graph"]({
            "op": "call_hierarchy", "path": str(target), "line": 1,
            "format": "json",
        })
        data = json.loads(out)  # vorher: "Expecting value: line 1 column 1"

        # R28-06: ein leeres Ergebnis ist "partial", nicht "ok".
        assert data["status"] in ("ok", "partial"), data
        assert "incoming" in data and "outgoing" in data
        assert data["direction"] in ("incoming", "outgoing", "both")
