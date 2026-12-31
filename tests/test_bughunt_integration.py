"""Integrationstests fuer den 8. Dispatcher ``bughunt`` in code_intel (0.6.154)."""

from __future__ import annotations

import json
from unittest.mock import MagicMock


def _catalog():
    from code_intel import _register_ast_tools, _register_bughunt
    from code_intel import namespaces as ns
    from code_intel.lsp.handlers import register_lsp_tools

    ns.reset_catalog()
    return ns.build_catalog(_register_ast_tools, register_lsp_tools, _register_bughunt)


def _bughunt_handler():
    from code_intel import namespaces as ns

    cat = _catalog()
    ctx = MagicMock()
    count = ns.register_namespaces(ctx, cat)
    assert count == 8
    for call in ctx.register_tool.call_args_list:
        if call.kwargs.get("name") == "bughunt":
            return call.kwargs["handler"], call.kwargs["schema"]
    raise AssertionError("bughunt-Dispatcher nicht registriert")


def test_bughunt_is_eighth_dispatcher_with_14_ops():
    cat = _catalog()
    handler, schema = _bughunt_handler()
    op_enum = schema["parameters"]["properties"]["op"]["enum"]
    expected = {"start", "finding", "list", "close", "delete", "scan", "triage",
                "verify", "fix", "report", "export", "history", "pattern", "stats",
                "help", "batch"}
    assert expected <= set(op_enum)
    assert callable(handler)
    assert len([k for k in cat if k.startswith("bug_hunt_")]) == 14


def test_legacy_bughunt_names_in_catalog():
    cat = _catalog()
    assert {"bug_hunt_start", "bug_hunt_scan", "bug_hunt_triage", "bug_hunt_report"} <= set(cat)


def test_bughunt_help_lists_ops():
    handler, _ = _bughunt_handler()
    out = handler({"op": "help", "topic": "scan"})
    data = json.loads(out)
    assert data["status"] == "ok"
    assert "bughunt" in json.dumps(data) or "scan" in json.dumps(data)


def test_bughunt_unknown_op_is_reported():
    handler, _ = _bughunt_handler()
    out = handler({"op": "gibtsnicht"})
    data = json.loads(out)
    assert data["status"] == "error"


def test_unknown_legacy_name_maps_to_bughunt_op():
    from code_intel import namespaces as ns

    assert ns._op_tool_name("bughunt", "scan") == "bug_hunt_scan"
    assert ns._op_tool_name("code_search", "overview") == "code_overview"


def test_hooks_pipeline_includes_bughunt_intent(monkeypatch):
    from code_intel import hooks

    # Kein tool_search-Zwang, damit der reine Intent-Pfad antwortet.
    monkeypatch.setenv("CODE_INTEL_TOOL_SEARCH", "0")
    out = hooks.on_pre_llm_call(messages=[{
        "role": "user", "content": "Mach einen Bug-Hunt Scan und triage die Findings",
    }])
    # t2 (0.6.176): Default-Flaeche ist die Einzel-Tool-Flaeche -> Hint nennt bug_hunt_*.
    assert out and "bug_hunt_start" in out


def test_manifest_declares_bughunt_and_finalize_hook():
    from pathlib import Path

    import yaml

    manifest = yaml.safe_load((Path(__file__).resolve().parents[1] / "plugin.yaml").read_text(encoding="utf-8"))
    # t2 (0.6.176): provides_tools = 79 Default-Einzeltools (bug_hunt_*);
    # der Dispatcher-Name "bughunt" steht nur im Namespace-Modus.
    assert "bug_hunt_start" in manifest["provides_tools"]
    assert "on_session_finalize" in manifest["provides_hooks"]

def test_intent_context_follows_mode_flip_within_ttl(monkeypatch):
    """t2-Folge (0.6.176): 60s-TTL-Cache lieferte nach Moduswechsel den alten Hint.

    _build_intent_context muss den Modus zuerst pruefen (und beim Wechsel den
    Cache leeren), sonst zeigt ein Hint tote Tool-Namen aus dem anderen Modus.
    """
    from code_intel.bughunt._compat import intent as bi

    monkeypatch.setenv("CODE_INTEL_TOOL_SEARCH", "0")
    monkeypatch.setenv("CODE_INTEL_NAMESPACES", "1")
    bi._INTENT_CACHE.clear()
    bi._CONTEXT_CACHE = None
    with_ns = bi._build_intent_context("bug")
    monkeypatch.setenv("CODE_INTEL_NAMESPACES", "0")
    without_ns = bi._build_intent_context("bug")
    assert with_ns and without_ns
    assert with_ns != without_ns
