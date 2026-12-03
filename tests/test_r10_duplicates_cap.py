"""R10-19: ``duplicates`` zeigt die Kappung und nutzt ein Zeitbudget.

Vorher war ``max_files`` unsichtbar ("keine Duplikate" konnte auch "200 von 4000
Dateien angesehen" heissen) und ``timeout`` galt zweimal — einmal fuer die
Sammelphase, einmal fuer die Aehnlichkeitspruefung.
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


@pytest.fixture()
def many_files(tmp_path):
    for i in range(6):
        (tmp_path / f"m{i}.py").write_text(
            f"def fn{i}(a, b):\n    x = a + b\n    return x * 2\n"
        )
    return tmp_path


class TestMaxFilesVisibility:
    def test_cap_is_reported(self, dispatch, many_files):
        out = json.loads(dispatch["code_review"]({
            "op": "duplicates", "path": str(many_files), "max_files": 2,
            "format": "json",
        }))

        assert out.get("files_scanned") == 2, out
        assert out.get("files_available") >= 6
        assert out.get("max_files_reached") is True

    def test_status_becomes_partial_when_capped(self, dispatch, many_files):
        out = json.loads(dispatch["code_review"]({
            "op": "duplicates", "path": str(many_files), "max_files": 2,
            "format": "json",
        }))
        assert out["status"] == "partial", out["status"]

    def test_no_cap_means_no_truncation(self, dispatch, many_files):
        out = json.loads(dispatch["code_review"]({
            "op": "duplicates", "path": str(many_files), "max_files": 0,
            "format": "json",
        }))
        assert out.get("max_files_reached") is None
        assert out.get("files_scanned") >= 6
