"""R10-6: ``overview`` respektiert MAX_FILE_BYTES wie seine Nachbarn.

Vorher las ``overview`` eine 5,5-MB-Datei komplett (63 Symbole, ``truncated``),
waehrend ``symbols`` sie uebersprang und ``complexity`` einen Fehler meldete —
drei Antworten auf dieselbe Datei, zwei davon falsch.
"""

from __future__ import annotations

import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))  # Werkstatt, nicht Live (R23-10)

from code_intel._limits import MAX_FILE_BYTES


@pytest.fixture(scope="module")
def dispatch():
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec["handler"] for spec in ns.build_tool_specs(catalog)}


@pytest.fixture(scope="module")
def big_file(tmp_path_factory):
    path = tmp_path_factory.mktemp("bigov") / "big.py"
    with path.open("w") as fh:
        for i in range(140_000):
            fh.write(f"def fn_{i}(a):\n    return a + {i}\n\n\n")
    assert path.stat().st_size > MAX_FILE_BYTES
    return path


def test_overview_skips_oversized_file(dispatch, big_file):
    out = json.loads(dispatch["code_search"]({
        "op": "overview", "path": str(big_file), "format": "json",
    }))

    assert out["status"] == "error"
    assert "MAX_FILE_BYTES" in out["error"]
    assert "NOT an empty file" in out["error"]


def test_overview_still_works_on_small_file(dispatch, tmp_path):
    path = tmp_path / "small.py"
    path.write_text("def a():\n    return 1\n")

    out = json.loads(dispatch["code_search"]({
        "op": "overview", "path": str(path), "format": "json",
    }))

    assert out["status"] == "ok"
    assert out["symbols"][0]["name"] == "a"
