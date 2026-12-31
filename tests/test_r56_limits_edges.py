"""R56-26/27: ``_limits`` — export-of/dropped ueber Geschwisterlisten; cap_output-Randwerte.

- R56-26: ``code_meta op=export`` meldete ``truncated.of=281`` (nur die groesste
  Datei-Liste), waehrend ``total_symbols_before_truncation=284`` war.
- R56-27: ``cap_output(limit=0|10)`` lieferte mehr als das Limit und verlor
  ``reason_code``/``hint``; ``max_items=-1`` ergab ``dropped > of``.
"""

from __future__ import annotations

import json

import pytest

from code_intel._limits import cap_output


def _export_payload() -> str:
    return json.dumps({
        "status": "partial",
        "symbols_by_file": {
            "big.py": [f"f{i}" for i in range(281)],
            "small.py": ["a", "b", "c"],
        },
        "total_symbols_before_truncation": 284,
    })


def test_export_of_ist_summe_ueber_geschwisterlisten():
    out = cap_output(_export_payload(), limit=1200)
    res = json.loads(out)
    tr = res["truncated"]
    delivered = sum(len(v) for v in res["symbols_by_file"].values())
    assert tr["of"] == 284, tr
    assert tr["dropped"] == 284 - delivered, tr
    assert delivered + tr["dropped"] == tr["of"]
    assert tr["by_path"]["symbols_by_file.big.py"]["of"] == 281
    assert tr["by_path"]["symbols_by_file.small.py"]["of"] == 3
    assert res["total_symbols_before_truncation"] == tr["of"]


@pytest.mark.parametrize("limit", [0, 1, 10, 100, 255, 256, 8192, -1])
@pytest.mark.parametrize("max_items", [0, 1, -1, None])
def test_cap_output_randwerte_bleiben_parsebar_und_konsistent(limit, max_items):
    payload = json.dumps({
        "status": "ok",
        "items": [f"item-{i}" for i in range(100)],
        "mermaid": "y" * 20000,
    })
    out = cap_output(payload, limit=limit, max_items=max_items)
    data = json.loads(out)  # nie kaputtes JSON
    tr = data.get("truncated")
    if isinstance(tr, dict) and "dropped" in tr:
        assert tr["dropped"] <= tr["of"], tr
        assert tr["of"] >= 0 and tr["dropped"] >= 0, tr
    if limit >= 256:
        assert len(out.encode("utf-8")) <= limit, (limit, len(out.encode("utf-8")))


def test_max_items_minus_eins_dropped_nicht_groesser_als_of():
    payload = json.dumps({"status": "ok", "items": [f"i{i}" for i in range(100)]})
    res = json.loads(cap_output(payload, limit=8192, max_items=-1))
    assert res["items"] == []
    assert res["truncated"]["dropped"] == 100 and res["truncated"]["of"] == 100


def test_kleines_limit_haelt_status_und_reason_code():
    payload = json.dumps({
        "status": "ok", "items": [f"item-{i}" for i in range(100)], "mermaid": "y" * 20000,
    })
    res = json.loads(cap_output(payload, limit=256))
    assert res["status"] == "ok"
    assert res["truncated"] is True
    assert res["reason_code"] == "truncated"
