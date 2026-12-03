"""R10-4: Eine zu grosse Datei ist nicht leer.

Der Groessendeckel aus 0.6.59 sprang auf denselben Rueckgabepfad wie „leere
Datei": ``total_lines: 0``, ``symbols: []`` und ``message: "File is empty (0
bytes)."`` bei ``status: ok`` — bei 360 001 Zeilen.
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
    path = tmp_path_factory.mktemp("big") / "big.py"
    with path.open("w") as fh:
        for i in range(140_000):
            fh.write(f"def fn_{i}(a):\n    return a + {i}\n\n\n")
    assert path.stat().st_size > MAX_FILE_BYTES, "Voraussetzung: Datei ueber dem Deckel"
    return path


def test_too_large_is_an_error_not_an_empty_file(dispatch, big_file):
    out = json.loads(dispatch["code_search"]({
        "op": "symbols", "path": str(big_file), "format": "json",
    }))

    assert out["status"] == "error"
    assert "File is empty" not in out["error"], out["error"]
    assert "MAX_FILE_BYTES" in out["error"]
    assert "NOT an empty file" in out["error"]


def test_truly_empty_file_keeps_its_message(dispatch, tmp_path):
    path = tmp_path / "empty.py"
    path.write_text("")

    out = json.loads(dispatch["code_search"]({
        "op": "symbols", "path": str(path), "format": "json",
    }))

    assert out["status"] == "ok"
    assert out["total_lines"] == 0
    assert "empty" in out.get("message", "").lower()
