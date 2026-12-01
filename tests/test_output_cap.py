"""Tests fuer die harte Ausgabe-Obergrenze (``_limits.cap_output``).

Warum: Gemessen am 2026-11-30 lieferte ``code_search`` im Mittel 12.745
Zeichen, im Maximum 85.355 (Rich-Panel) — das 139-fache des Medians (612).
Eine unkalkulierbare Antwortgroesse macht ein Tool fuer einen Agenten teurer
als ``terminal | grep``; genau deshalb wurde es gemieden. Der Cap macht die
Kosten vorhersagbar und haelt JSON parsebar.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def limits():
    """Echtes ``_limits`` laden (conftest ersetzt Module sonst durch Mocks)."""
    spec = importlib.util.spec_from_file_location(
        "_code_intel_limits_undertest", PLUGIN_DIR / "_limits.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _big_list(n: int = 300, width: int = 200) -> str:
    return json.dumps(
        {"items": [{"path": f"src/file_{i}.py", "note": "x" * width} for i in range(n)]},
        ensure_ascii=False,
    )


class TestCapOutput:
    def test_small_answer_untouched(self, limits):
        small = json.dumps({"symbols": [{"name": "a"}]})
        assert limits.cap_output(small) == small

    def test_limit_is_eight_kilobytes(self, limits):
        assert limits.MAX_OUTPUT_BYTES == 8 * 1024

    def test_large_json_stays_valid_and_reports_truncation(self, limits):
        raw = _big_list()
        assert len(raw.encode()) > limits.MAX_OUTPUT_BYTES
        capped = limits.cap_output(raw, hint="narrow with path=")
        assert len(capped.encode("utf-8")) <= limits.MAX_OUTPUT_BYTES
        data = json.loads(capped)  # darf nicht mitten im String abreissen
        assert data["truncated"]["of"] == 300
        assert data["truncated"]["dropped"] > 0
        assert "narrow with path=" in data["truncated"]["hint"]

    def test_large_plain_text_gets_marker(self, limits):
        blob = "Zeile mit Symbol\n" * 5000
        capped = limits.cap_output(blob)
        assert len(capped.encode("utf-8")) <= limits.MAX_OUTPUT_BYTES + 200
        assert "truncated" in capped
        assert capped.startswith("Zeile mit Symbol")

    def test_huge_dict_without_list_returns_meta(self, limits):
        payload = {f"k{i}": "v" * 200 for i in range(200)}
        capped = limits.cap_output(json.dumps(payload))
        data = json.loads(capped)
        assert data["truncated"] is True
        assert data["bytes"] > limits.MAX_OUTPUT_BYTES
        assert isinstance(data["keys"], list)

    def test_bytes_not_characters_are_the_measure(self, limits):
        # Umlaute belegen 2 Byte in UTF-8: 5000 Zeichen * 2 = 10 KB > 8 KB
        raw = json.dumps({"text": "ä" * 5000}, ensure_ascii=False)
        assert len(raw) < limits.MAX_OUTPUT_BYTES  # Zeichenlaenge taeuscht
        capped = limits.cap_output(raw)
        assert len(capped.encode("utf-8")) <= limits.MAX_OUTPUT_BYTES + 200


class TestMaxItemsCap:
    """R8-05: ``op=help`` bewirbt ``max_items``/``max_tokens`` — jetzt wirken sie."""

    def test_max_items_truncates_even_when_small(self, limits):
        payload = json.dumps({"results": [{"i": i} for i in range(120)]})
        assert len(payload.encode()) < limits.MAX_OUTPUT_BYTES  # klein genug
        capped = limits.cap_output(payload, max_items=50)
        data = json.loads(capped)
        assert len(data["results"]) == 50
        assert data["truncated"]["dropped"] == 70
        assert data["truncated"]["of"] == 120

    def test_max_items_none_keeps_small_payload(self, limits):
        payload = json.dumps({"results": [{"i": i} for i in range(10)]})
        assert limits.cap_output(payload) == payload

    def test_max_items_does_not_overflow_the_byte_limit(self, limits):
        payload = json.dumps({"results": [{"i": i, "note": "x" * 500} for i in range(120)]})
        capped = limits.cap_output(payload, max_items=100)
        assert len(capped.encode("utf-8")) <= limits.MAX_OUTPUT_BYTES
        json.loads(capped)  # bleibt parsebar


def test_dispatch_applies_the_advertised_caps():
    """R8-05: ``max_items`` aus ``op=help`` wird im Dispatch durchgesetzt."""
    from code_intel import namespaces as ns
    from code_intel.tools import op_meta

    caps = op_meta.caps_for("search")
    n = caps["max_items"] + 20

    def _handler(args):
        return json.dumps({"status": "ok", "results": [{"i": i} for i in range(n)]})

    catalog = {
        "code_search": {
            "handler": _handler,
            "schema": {
                "parameters": {
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                }
            },
        }
    }
    handler = ns._make_handler("code_search", ["search"], catalog)
    out = json.loads(handler({"op": "search", "path": "x"}))
    assert len(out["results"]) == caps["max_items"]
