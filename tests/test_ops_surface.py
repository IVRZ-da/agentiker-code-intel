"""Schema voll (t5): alle agentenrelevanten Ops stehen im Enum + Param-Merge.

Beschluss 2026-12-29: Vollnutzung vor Token-Sparen. Die fruehere Diaet (36 Kern-Ops
sichtbar, 45 hinter op=advanced) machte den Grossteil unsichtbar. Jetzt: jede Op
eines Dispatchers (ausser den 7 reinen Editor-Ops) steht im Schema-Enum und ihre
Parameter im Gruppen-Schema; op=advanced/subop ist weg, Editor-Ops auch aus der
Prompt-Ops-Zeile.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

ns = importlib.import_module("code_intel.namespaces")

#: 45 Ops, die vorher hinter op=advanced versteckt waren (Task t5).
FORMERLY_ADVANCED = (
    "search_by_error", "explain", "query", "completion", "highlight", "semantic_tokens",
    "implementations", "type_definition", "type_hierarchy", "document_symbols",
    "signatures", "prepare_rename", "callees", "call_hierarchy", "blast_radius",
    "impact", "graph_query", "cycle_detector", "hot_paths", "complexity",
    "diagram_symbol", "insert_after", "move", "safe_delete", "format",
    "migration", "review_assistant", "pr_impact", "security_scan", "unused_finder",
    "duplicates", "tests_for_symbol", "ui_gap", "git_diff_file", "git_log_symbol",
    "timeline", "export", "dependency_risk",
    "workspace_summary", "framework", "docstring_generate", "generate_tests",
)

#: Die 7 reinen Editor-Ops: nie im Enum, nie in der Prompt-Zeile.
EDITOR_OPS = (
    "inlay_hints", "inline_values", "selection_range", "code_lens",
    "linked_editing", "document_links", "folding_range",
)


@pytest.fixture(scope="module")
def specs():
    from code_intel import _register_ast_tools, _register_bughunt
    from code_intel.lsp.handlers import register_lsp_tools

    ns.reset_catalog()
    catalog = ns.build_catalog(_register_ast_tools, register_lsp_tools, _register_bughunt)
    return {s["name"]: s for s in ns.build_tool_specs(catalog)}


def _enum(spec: dict) -> list:
    return spec["schema"]["parameters"]["properties"]["op"]["enum"]


class TestEnumCompleteness:
    def test_no_advanced_route_left(self, specs):
        for group, spec in specs.items():
            assert "advanced" not in _enum(spec), group
            assert spec.get("advanced_ops") == [], group
            assert "subop" not in spec["schema"]["parameters"]["properties"], group

    def test_every_group_op_is_in_enum(self, specs):
        for group, spec in specs.items():
            expected = {"help", "batch", *spec["ops"]}
            assert set(_enum(spec)) == expected, group

    def test_all_45_formerly_advanced_ops_are_visible(self, specs):
        visible = {op for spec in specs.values() for op in _enum(spec)}
        missing = [op for op in FORMERLY_ADVANCED if op not in visible]
        assert not missing, f"noch unsichtbar: {missing}"

    def test_editor_ops_never_in_enum(self, specs):
        visible = {op for spec in specs.values() for op in _enum(spec)}
        leaked = [op for op in EDITOR_OPS if op in visible]
        assert not leaked, f"Editor-Ops im Enum: {leaked}"

    def test_78_visible_ops_total(self, specs):
        pairs = [(group, op) for group, spec in specs.items() for op in spec["ops"]]
        # t2 (0.6.176): 11 tote Ops (Editor-/Projekt-/Metrics-Ops) entfernt.
        assert len(pairs) == 78
        # "export" gibt es in code_meta UND bughunt — je Dispatcher zaehlt es.
        assert len(set(pairs)) == 78


class TestParamMerge:
    def test_advanced_op_params_are_in_group_schema(self, specs):
        search_props = specs["code_search"]["schema"]["parameters"]["properties"]
        assert "error" in search_props, "search_by_error-Parameter fehlt"
        assert "intent" in search_props, "query-Parameter fehlt"
        review_props = specs["code_review"]["schema"]["parameters"]["properties"]
        assert "min_lines" in review_props, "duplicates-Parameter fehlt"
        assert "kinds" in review_props, "unused_finder-Parameter fehlt"


class TestPromptLine:
    def test_ops_uebersicht_omits_editor_ops(self):
        init = importlib.import_module("code_intel")
        text = init._ops_uebersicht()
        for op in EDITOR_OPS:
            assert op not in text, f"Editor-Op {op} steht noch in der Prompt-Zeile"
        for op in ("impact", "security_scan", "tests_for_symbol", "generate_tests"):
            assert op in text, f"{op} fehlt in der Prompt-Zeile"
