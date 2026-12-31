"""Eager-Markierung: code_search steht direkt im Tool-Set (A, 0.6.152).

Hermes' ``tools/tool_search.py::is_deferrable_tool_name()`` behaelt ein Tool
nur dann eager, wenn es in ``toolsets._HERMES_CORE_TOOLS`` steht. Plugin-Tools
stehen dort nie — ohne den Append ist ``code_search`` nur ueber die Bridge
(``tool_call``) erreichbar. Gemessen (30 Tage): 87 % aller code_*-Calls gehen
auf code_search; die uebrigen sechs Dispatcher bleiben deferred.
"""

from __future__ import annotations

import sys
import types
from unittest.mock import patch

import code_intel
from code_intel import EAGER_TOOLS, _mark_tools_eager
from code_intel.namespaces import GROUPS


def _fake_toolsets(core):
    mod = types.ModuleType("toolsets")
    mod._HERMES_CORE_TOOLS = core
    mod.TOOLSETS = {"default": ["terminal"]}
    return mod


def test_eager_tools_default_are_core_four():
    """t2 (2026-12-31): Default = Deferred-Einzeltools; nur 4 Arbeitstiere eager."""
    assert EAGER_TOOLS == (
        "code_search", "code_symbols", "code_overview", "code_diagnostics",
    )
    assert code_intel._EAGER_DISPATCHER_DEFAULT == (
        "code_search", "code_lsp", "code_graph", "code_edit",
        "code_review", "code_git", "code_meta", "bughunt",
    )
    for name in EAGER_TOOLS:
        if name == "code_search":
            # Name teilen sich Dispatcher-Gruppe und Legacy-Tool (dokumentiert
            # in test_manifest_capabilities.py: overlap == {code_search}).
            continue
        assert name not in GROUPS, f"{name} ist ein Dispatcher, kein Einzeltool"


def test_eager_default_follows_mode(monkeypatch):
    """Namespace-Modus (Flag=1) bekommt wieder die 8 Dispatcher eager."""
    monkeypatch.delenv("CODE_INTEL_EAGER_TOOLS", raising=False)
    monkeypatch.delenv("CODE_INTEL_NAMESPACES", raising=False)
    assert code_intel._eager_default() == code_intel._EAGER_DEFAULT
    monkeypatch.setenv("CODE_INTEL_NAMESPACES", "1")
    assert code_intel._eager_default() == code_intel._EAGER_DISPATCHER_DEFAULT


def test_mark_tools_eager_appends_all_dispatchers(monkeypatch):
    fake = _fake_toolsets(["terminal", "read_file"])
    monkeypatch.setitem(sys.modules, "toolsets", fake)
    monkeypatch.delenv("HERMES_PLUGIN_HOST_PROCESS", raising=False)
    monkeypatch.delenv("CODE_INTEL_EAGER_TOOLS", raising=False)

    _mark_tools_eager()

    assert fake._HERMES_CORE_TOOLS == ["terminal", "read_file", *EAGER_TOOLS]
    assert fake.TOOLSETS == {"default": ["terminal"]}, "TOOLSETS darf nicht mutiert werden"


def test_mark_tools_eager_is_idempotent(monkeypatch):
    fake = _fake_toolsets([])
    monkeypatch.setitem(sys.modules, "toolsets", fake)
    monkeypatch.delenv("HERMES_PLUGIN_HOST_PROCESS", raising=False)
    monkeypatch.delenv("CODE_INTEL_EAGER_TOOLS", raising=False)

    _mark_tools_eager()
    _mark_tools_eager()

    assert fake._HERMES_CORE_TOOLS == list(EAGER_TOOLS)


class TestEagerSetting:
    """Ruecknahme ohne Codeaenderung: Setting eager_tools / Env CODE_INTEL_EAGER_TOOLS."""

    def test_subset_via_env(self, monkeypatch):
        # R56-20: code_edit ist ein Dispatcher — gilt nur im Namespace-Modus.
        monkeypatch.setenv("CODE_INTEL_NAMESPACES", "1")
        monkeypatch.setenv("CODE_INTEL_EAGER_TOOLS", "code_search,code_edit")
        assert code_intel._eager_tools() == ("code_search", "code_edit")

    def test_unknown_names_are_filtered(self, monkeypatch):
        monkeypatch.setenv("CODE_INTEL_NAMESPACES", "1")
        monkeypatch.setenv("CODE_INTEL_EAGER_TOOLS", "code_search, nope, code_lsp")
        assert code_intel._eager_tools() == ("code_search", "code_lsp")

    def test_empty_or_invalid_falls_back_to_default(self, monkeypatch):
        monkeypatch.setenv("CODE_INTEL_EAGER_TOOLS", "nope,foo")
        assert code_intel._eager_tools() == EAGER_TOOLS

    def test_mark_uses_env_list(self, monkeypatch):
        fake = _fake_toolsets(["terminal"])
        monkeypatch.setitem(sys.modules, "toolsets", fake)
        monkeypatch.delenv("HERMES_PLUGIN_HOST_PROCESS", raising=False)
        monkeypatch.setenv("CODE_INTEL_EAGER_TOOLS", "code_search")
        _mark_tools_eager()
        assert fake._HERMES_CORE_TOOLS == ["terminal", "code_search"]


def test_mark_tools_eager_tuple_is_left_alone(monkeypatch, caplog):
    """Kein Attribut-Rebind: ein Nicht-list-Typ bleibt unveraendert (Validator)."""
    fake = _fake_toolsets(("terminal",))
    monkeypatch.setitem(sys.modules, "toolsets", fake)
    monkeypatch.delenv("HERMES_PLUGIN_HOST_PROCESS", raising=False)

    with caplog.at_level("WARNING"):
        _mark_tools_eager()

    assert fake._HERMES_CORE_TOOLS == ("terminal",)
    assert any("statt list" in r.message for r in caplog.records)


def test_mark_tools_eager_skips_in_plugin_host(monkeypatch, caplog):
    fake = _fake_toolsets([])
    monkeypatch.setitem(sys.modules, "toolsets", fake)
    monkeypatch.setenv("HERMES_PLUGIN_HOST_PROCESS", "1")

    with caplog.at_level("WARNING"):
        _mark_tools_eager()

    assert fake._HERMES_CORE_TOOLS == [], "im Plugin-Host wirkt der Append nicht"
    assert any("Plugin-Host" in r.message for r in caplog.records)


def test_mark_tools_eager_unexpected_type_is_fail_open(monkeypatch, caplog):
    fake = _fake_toolsets("keine-liste")
    monkeypatch.setitem(sys.modules, "toolsets", fake)
    monkeypatch.delenv("HERMES_PLUGIN_HOST_PROCESS", raising=False)

    with caplog.at_level("WARNING"):
        _mark_tools_eager()

    assert fake._HERMES_CORE_TOOLS == "keine-liste"
    assert any("statt list" in r.message for r in caplog.records)


def test_mark_tools_eager_missing_module_is_fail_open(monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "toolsets", None)  # ImportError erzwingen
    monkeypatch.delenv("HERMES_PLUGIN_HOST_PROCESS", raising=False)

    with caplog.at_level("WARNING"):
        _mark_tools_eager()

    assert any("fehlgeschlagen" in r.message for r in caplog.records)


def test_register_marks_tools_eager(monkeypatch):
    """register() muss die Markierung anstossen — sonst bleibt code_search deferred."""
    fake = _fake_toolsets([])
    monkeypatch.setitem(sys.modules, "toolsets", fake)
    monkeypatch.delenv("HERMES_PLUGIN_HOST_PROCESS", raising=False)

    # Die uebrigen register()-Schritte sind hier nicht das Ziel.
    with patch.object(code_intel, "_ensure_deps"), \
            patch.object(code_intel, "_register_command_and_hooks"), \
            patch.object(code_intel, "_register_steering_section"), \
            patch.object(code_intel, "_register_bundled_skill"):
        code_intel.register(object())

    assert "code_search" in fake._HERMES_CORE_TOOLS
    assert "code_symbols" in fake._HERMES_CORE_TOOLS
    assert "code_lsp" not in fake._HERMES_CORE_TOOLS
