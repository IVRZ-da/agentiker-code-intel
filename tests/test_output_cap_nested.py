"""Regressionstests fuer den Ausgabe-Deckel (Bughunt Runde 9, R9-01).

Der Deckel aus R8-05 kuerzte nur Top-Level-Listen aus ``_LIST_KEYS``. Sobald
ein grosser Skalar-String im selben Dict lag (``mermaid``) oder die Daten
verschachtelt waren (``files[].symbols``, ``symbols_by_file``), blieb kein
Kuerzungsschritt und die ganze Antwort wurde durch einen Metadaten-Stub
ersetzt: ``dependency_graph`` lieferte 0 statt 19 Kanten, ``op=export`` 0 von
15.818 Symbolen.

Diese Tests halten fest, dass Nutzlast erhalten bleibt und ``truncated``
sichtbar macht, was fehlt.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def limits():
    spec = importlib.util.spec_from_file_location(
        "_code_intel_limits_nested_undertest", PLUGIN_DIR / "_limits.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _meta_stub(data) -> bool:
    """Ein Stub ist ``{"truncated": True, "bytes": …, "keys": […]}``."""
    return isinstance(data, dict) and data.get("truncated") is True


class TestNestedPayloadSurvives:
    def test_dependency_graph_keeps_edges(self, limits):
        """grosser Mermaid-String darf die Kanten nicht verdraengen."""
        payload = {
            "path": "/repo",
            "direction": "LR",
            "files": 48,
            "edges": [{"from": f"a{i}.py", "to": f"b{i}.py"} for i in range(19)],
            "mermaid": "graph LR\n" + "    a.py --> b.py\n" * 3000,
        }
        raw = json.dumps(payload)
        assert len(raw.encode()) > 8 * 1024

        data = json.loads(limits.cap_output(raw, hint="h"))
        assert not _meta_stub(data), "Kanten wurden durch einen Stub ersetzt"
        assert len(data["edges"]) == 19
        assert data["files"] == 48
        assert "mermaid" in data["truncated"]["strings"]

    def test_export_keeps_symbols_by_file(self, limits):
        """``op=export`` liefert ein Dict aus Listen — die muessen gekuerzt werden."""
        payload = {
            "project": "/repo",
            "total_files": 300,
            "total_symbols": 15818,
            "symbols_by_file": {
                f"src/mod_{i}.py": [
                    {"name": f"fn_{i}_{j}", "line": j, "kind": "function"}
                    for j in range(60)
                ]
                for i in range(300)
            },
        }
        raw = json.dumps(payload)
        assert len(raw.encode()) > 100 * 1024

        data = json.loads(limits.cap_output(raw))
        assert not _meta_stub(data)
        assert data["total_symbols"] == 15818
        delivered = sum(len(v) for v in data["symbols_by_file"].values())
        assert delivered > 0, "kein einziges Symbol ausgeliefert"
        assert data["truncated"]["dropped"] > 0

    def test_overview_dir_keeps_files(self, limits):
        """``files[].symbols`` ist die Struktur von ``overview <dir>``."""
        payload = {
            "status": "ok",
            "path": "/repo",
            "count": 300,
            "files": [
                {
                    "path": f"src/f{i}.py",
                    "symbols": [
                        {"name": f"s{i}_{j}", "signature": "def x(): " + "y" * 40}
                        for j in range(40)
                    ],
                }
                for i in range(300)
            ],
        }
        data = json.loads(limits.cap_output(json.dumps(payload)))
        assert not _meta_stub(data)
        assert len(data["files"]) > 0
        assert any(file["symbols"] for file in data["files"])
        paths = data["truncated"].get("paths", [])
        assert "files" in paths or "files.symbols" in paths

    def test_top_level_list_is_wrapped_not_cut(self, limits):
        raw = json.dumps([{"path": f"f{i}.py", "note": "x" * 200} for i in range(300)])
        data = json.loads(limits.cap_output(raw))
        assert isinstance(data, dict)
        assert data["status"] == "ok"
        assert isinstance(data["items"], list)
        assert 0 < len(data["items"]) < 300


class TestSearchKeepsMoreThanHalving:
    def test_binary_search_retains_most_items(self, limits):
        """Die alte Halbierung behielt 50 von 100 — Platz fuer ~79."""
        payload = {"items": [{"i": i, "pad": "y" * 80} for i in range(100)]}
        raw = json.dumps(payload)
        assert len(raw.encode()) > limits.MAX_OUTPUT_BYTES

        data = json.loads(limits.cap_output(raw))
        kept = len(data["items"])
        assert kept > 60, f"nur {kept} von 100 Elementen behalten"
        assert data["truncated"]["of"] == 100


class TestByteWiseCut:
    def test_plain_text_respects_the_byte_limit(self, limits):
        blob = "ä" * 9000  # 9000 Zeichen, 18.000 Byte
        capped = limits.cap_output(blob)
        assert len(capped.encode("utf-8")) <= limits.MAX_OUTPUT_BYTES
        assert "truncated" in capped
        assert "bytes" in capped

    def test_panel_framing_does_not_overflow(self, limits):
        panel = ("│ " + "ä" * 40 + " │\n") * 400
        capped = limits.cap_output(panel)
        assert len(capped.encode("utf-8")) <= limits.MAX_OUTPUT_BYTES


class TestNoNeedlessWork:
    def test_small_dict_is_returned_verbatim(self, limits):
        """Fr\u00fcher wurde jedes Dict neu serialisiert (Einrueckung weg, R9A-13)."""
        raw = json.dumps({"status": "ok", "symbols": [{"name": "x"}]}, indent=2)
        assert limits.cap_output(raw, max_items=50) == raw

    def test_scalar_only_dict_still_falls_back_to_meta(self, limits):
        payload = {f"k{i}": "v" * 200 for i in range(200)}
        data = json.loads(limits.cap_output(json.dumps(payload)))
        assert data["truncated"] is True
        assert data["bytes"] > limits.MAX_OUTPUT_BYTES
