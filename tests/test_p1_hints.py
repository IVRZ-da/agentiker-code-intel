"""P1/t5: Turn-Hint, _INTENT_OPS und code_edit-Schema/Regel."""

from __future__ import annotations

import code_intel.hooks as hooks
import code_intel.namespaces as ns
from code_intel.tools.ast_edit_tools import schemas


def _hint(monkeypatch, deferred: bool) -> str:
    # Dispatcher-Form: seit t2 (2026-12-31) nur noch per Flag, Default = Einzeltools.
    monkeypatch.setenv("CODE_INTEL_NAMESPACES", "1")
    monkeypatch.setattr(hooks, "_tool_search_defers_code_tools", lambda: deferred)
    monkeypatch.setattr(hooks, "_tool_search_eager_dispatchers", lambda: set())
    monkeypatch.setattr(hooks, "namespaces_enabled", lambda: True, raising=False)
    return hooks._build_intent_hint(["/home/jo/dev/plugins/code_intel/hooks.py"], "")


def test_hint_eager_has_no_line1_placeholder(monkeypatch):
    text = _hint(monkeypatch, deferred=False)
    assert "line=1" not in text, "Platzhalter line=1 laedt zum Blind-Kopieren ein"
    assert "line=<Zeilennr>" in text
    assert 'op="replace_body"' in text
    assert "Modul-Konstanten" in text
    assert "dry_run=true" in text


def test_hint_deferred_has_replace_body_and_rule(monkeypatch):
    text = _hint(monkeypatch, deferred=True)
    assert "replace_body" in text
    assert "Source-Edit" in text
    assert '"line":"<Zeilennr>"' in text or '"line": "<Zeilennr>"' in text
    assert 'line=1' not in text


def test_intent_ops_find():
    hint = hooks._intent_ops_hinweis("wo ist die Funktion guard_write")
    assert "code_search op=find" in hint, hint


def test_intent_ops_repo_map():
    hint = hooks._intent_ops_hinweis("gib mir einen ueberblick ueber das Projekt")
    assert "repo_map" in hint, hint


def test_intent_ops_constant_edit():
    hint = hooks._intent_ops_hinweis("Konstante _FALLBACK_DENY_PATHS ändern")
    assert "replace_body" in hint, hint


def test_code_edit_description_mentions_module_constant():
    desc = ns.GROUPS["code_edit"]["description"]
    assert "function body" not in desc
    assert "module constant" in desc


def test_replace_body_schema_mentions_assignment():
    desc = schemas.CODE_REPLACE_BODY_SCHEMA["parameters"]["properties"]["new_body"]["description"] \
        if "parameters" in schemas.CODE_REPLACE_BODY_SCHEMA else \
        schemas.CODE_REPLACE_BODY_SCHEMA["inputSchema"]["properties"]["new_body"]["description"]
    assert "assignment" in desc
    assert "module-level" in desc
