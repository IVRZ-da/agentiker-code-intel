"""Konsolidierung: die zwei echten Verluste aus Scout leben in code_intel.

* ``code_meta op=framework`` (aus ``analysis_framework``, 35 Calls)
* ``code_review op=ui_gap`` (aus ``analysis_ui_gap``, 10 Calls)

Der Rest der analysis-Domain war in code_intel schon vorhanden und wurde in
Scout gestrichen (siehe scout/references/abgabe-mapping.md).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent


def _json_payload(out: str) -> str:
    """fmt_ok liefert je nach Modus Panel oder JSON — hier zaehlt der Inhalt."""
    return out


@pytest.fixture()
def nextjs_project(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({
        "name": "demo",
        "dependencies": {"next": "15.0.0", "react": "19.0.0"},
    }), encoding="utf-8")
    (tmp_path / "next.config.js").write_text("module.exports = {}", encoding="utf-8")
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "page.tsx").write_text(
        "export default function Home(){return null}", encoding="utf-8")
    (tmp_path / "app" / "products").mkdir()
    (tmp_path / "app" / "products" / "page.tsx").write_text(
        "export default function P(){return null}", encoding="utf-8")
    for mod in ("orders", "billing"):
        (tmp_path / "src" / "modules" / mod).mkdir(parents=True)
        (tmp_path / "src" / "modules" / mod / "index.ts").write_text(
            "export const x = 1", encoding="utf-8")
    (tmp_path / "src" / "api" / "admin" / "billing").mkdir(parents=True)
    (tmp_path / "src" / "api" / "admin" / "billing" / "route.ts").write_text(
        "export async function GET(){}", encoding="utf-8")
    return tmp_path


# ─── Registrierung / Meta ────────────────────────────────────────────────────


def _catalog():
    from code_intel import _register_ast_tools
    from code_intel import namespaces as ns
    from code_intel.lsp.handlers import register_lsp_tools

    ns.reset_catalog()
    try:
        return ns.build_catalog(_register_ast_tools, register_lsp_tools)
    finally:
        ns.reset_catalog()


def test_new_ops_are_registered_and_in_groups():
    from code_intel.namespaces import GROUPS

    catalog = _catalog()
    assert "code_framework" in catalog
    assert "code_ui_gap" in catalog
    assert "framework" in GROUPS["code_meta"]["ops"]
    assert "ui_gap" in GROUPS["code_review"]["ops"]


def test_op_meta_matches_catalog():
    from code_intel.tools import op_meta

    problems = op_meta.validate_against(_catalog())
    assert problems == []


def test_examples_validate_for_new_ops():
    from code_intel.tools import op_meta

    for op in ("framework", "ui_gap"):
        example = op_meta.example_for(op)
        assert example["op"] == op
        assert "path" in example


# ─── code_meta op=framework ─────────────────────────────────────────────────


def test_framework_detects_nextjs_and_react(nextjs_project):
    from code_intel.tools.framework_op import code_framework_tool

    out = code_framework_tool(str(nextjs_project))
    assert "nextjs" in out
    assert "react" in out


def test_framework_categories_filter(nextjs_project):
    from code_intel.tools.framework_op import CODE_FRAMEWORK_SCHEMA, _handle_code_framework

    out = _handle_code_framework({"path": str(nextjs_project), "categories": ["frontend"]})
    assert "nextjs" in out
    # language-Kategorie ist gefiltert (python/node-JS zeigen sonst als language)
    assert "'language'" not in out
    assert CODE_FRAMEWORK_SCHEMA["name"] == "code_framework"


def test_framework_fast_mode_works(nextjs_project):
    from code_intel.tools.framework_op import code_framework_tool

    assert "nextjs" in code_framework_tool(str(nextjs_project), fast=True)


def test_framework_rejects_bad_paths(tmp_path):
    from code_intel.tools.framework_op import code_framework_tool

    assert "required" in code_framework_tool("").lower()
    assert "not found" in code_framework_tool(str(tmp_path / "nope")).lower()
    f = tmp_path / "a.txt"
    f.write_text("x", encoding="utf-8")
    assert "not a directory" in code_framework_tool(str(f)).lower()


def test_framework_caps_evidence(nextjs_project):
    from code_intel.tools.framework_op import _cap_evidence

    profile = {"frameworks": {"frontend": [
        {"name": "x", "evidence": [{"source": str(i)} for i in range(25)]},
    ]}}
    _cap_evidence(profile, limit=10)
    fw = profile["frameworks"]["frontend"][0]
    assert len(fw["evidence"]) == 10
    assert fw["evidence_total"] == 25


# ─── code_review op=ui_gap ──────────────────────────────────────────────────


def test_ui_gap_finds_modules_and_gaps(nextjs_project):
    from code_intel.tools.ui_gap import code_ui_gap_tool

    out = code_ui_gap_tool(str(nextjs_project), "json")
    assert "billing" in out
    assert "orders" in out
    assert "orders" in out and "has_admin" in out


def test_ui_gap_text_and_mermaid(nextjs_project):
    from code_intel.tools.ui_gap import code_ui_gap_tool

    text = code_ui_gap_tool(str(nextjs_project), "text")
    assert "billing" in text
    mermaid = code_ui_gap_tool(str(nextjs_project), "mermaid")
    assert "graph TD" in mermaid


def test_ui_gap_errors(nextjs_project):
    from code_intel.tools.ui_gap import code_ui_gap_tool

    assert "required" in code_ui_gap_tool("").lower()
    assert "not found" in code_ui_gap_tool(str(nextjs_project / "nope")).lower()


def test_ui_gap_without_ui_layers_warns(tmp_path):
    from code_intel.tools.ui_gap import code_ui_gap_tool

    (tmp_path / "README.md").write_text("leer", encoding="utf-8")
    out = code_ui_gap_tool(str(tmp_path))
    assert "keine ui-layer" in out.lower() or "no ui" in out.lower()


# ─── Port-Sauberkeit ────────────────────────────────────────────────────────


def test_ported_modules_do_not_import_scout():
    files = [
        "tools/framework_op.py",
        "tools/ui_gap.py",
        "tools/ui_mapping.py",
        "tools/ui_discovery.py",
    ]
    files += [f"tools/framework_detect/{n}" for n in (
        "__init__.py", "base.py", "catalog.py", "dependency_data.py",
        "generic.py", "loader.py", "public.py", "yaml_rule_loader.py")]
    for rel in files:
        text = (PLUGIN_ROOT / rel).read_text(encoding="utf-8")
        assert "scout." not in text, rel
        assert "from scout" not in text, rel
        assert "_try_generate_plan_from_gaps" not in text, rel


def test_yaml_rules_shipped():
    rules = list((PLUGIN_ROOT / "data" / "rules").glob("*.yaml"))
    assert len(rules) >= 9
