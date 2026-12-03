"""R10-A7 / R9A-11 / B9 / B11 — vier Ehrlichkeits-Lücken.

A7:  ``console.log(x)`` galt als Regex (der Punkt), traf aber nichts.
R9A-11: ``overview`` meldete ``count: 50`` zu 11 gelieferten Dateien.
B9:  ``ignored_fields`` verschwand im Panel-Modus vollstaendig.
B11: ``kind`` verlor sein Enum im Gruppen-Merge, ``export`` nahm ``interface`` nicht.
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


class TestFallbackPatternDetection:
    def test_member_call_is_not_a_regex(self):
        from code_intel.tools.batch import _is_code_fragment

        assert _is_code_fragment("console.log(x)") is True
        assert _is_code_fragment("a.*b") is False
        assert _is_code_fragment(r"\d+") is False

    def test_member_call_is_found(self, dispatch, tmp_path):
        path = tmp_path / "app.js"
        path.write_text("console.log(x)\n")

        out = json.loads(dispatch["code_edit"]({
            "op": "batch_refactor", "path": str(tmp_path),
            "pattern": "console.log(x)", "rewrite": "console.info(x)",
            "language": "javascript", "dry_run": True,
        }))

        assert out["status"] == "ok", out
        assert out["total_matches"] == 1, out


class TestOverviewCount:
    def test_count_matches_delivered_files(self, dispatch, tmp_path):
        for i in range(60):
            (tmp_path / f"m{i}.py").write_text(f"def f{i}():\n    return {i}\n")

        out = json.loads(dispatch["code_search"]({
            "op": "overview", "path": str(tmp_path), "format": "json",
        }))

        if out.get("truncated"):
            assert out["count"] == len(out["files"]), (out["count"], len(out["files"]))
            assert out.get("count_before_truncation", 0) >= out["count"]


class TestIgnoredFieldsPanelMode:
    def test_panel_output_carries_the_hint(self, dispatch, tmp_path):
        path = tmp_path / "a.py"
        path.write_text("import os\n")

        out = dispatch["code_review"]({
            "op": "unused_finder", "path": str(path),
            "bogus_field": 1, "format": "panel",
        })

        assert "does not read" in out, out[:300]
        assert "bogus_field" in out


class TestKindEnum:
    def test_group_schema_declares_kind_enum(self):
        import code_intel
        from code_intel import namespaces as ns
        from code_intel.lsp_bridge import register_lsp_tools

        catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
        spec = next(s for s in ns.build_tool_specs(catalog) if s["name"] == "code_meta")
        kind = spec["schema"]["parameters"]["properties"]["kind"]

        assert "enum" in kind, kind
        assert "interface" in kind["enum"]

    def test_export_accepts_interface(self, dispatch, tmp_path):
        path = tmp_path / "a.ts"
        path.write_text("interface Foo { name: string }\n")

        out = json.loads(dispatch["code_meta"]({
            "op": "export", "path": str(path), "kind": "interface", "format": "json",
        }))

        assert out["status"] == "ok", out
        assert out.get("total_symbols", 0) >= 1, out
