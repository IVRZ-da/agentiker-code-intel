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


def test_eager_tools_are_search_and_lsp():
    assert EAGER_TOOLS == ("code_search", "code_lsp")
    for name in EAGER_TOOLS:
        assert name in GROUPS, f"{name} ist kein Dispatcher"


def test_mark_tools_eager_appends_code_search(monkeypatch):
    fake = _fake_toolsets(["terminal", "read_file"])
    monkeypatch.setitem(sys.modules, "toolsets", fake)
    monkeypatch.delenv("HERMES_PLUGIN_HOST_PROCESS", raising=False)

    _mark_tools_eager()

    assert fake._HERMES_CORE_TOOLS == [
        "terminal", "read_file", "code_search", "code_lsp"
    ]
    assert fake.TOOLSETS == {"default": ["terminal"]}, "TOOLSETS darf nicht mutiert werden"


def test_mark_tools_eager_is_idempotent(monkeypatch):
    fake = _fake_toolsets([])
    monkeypatch.setitem(sys.modules, "toolsets", fake)
    monkeypatch.delenv("HERMES_PLUGIN_HOST_PROCESS", raising=False)

    _mark_tools_eager()
    _mark_tools_eager()

    assert fake._HERMES_CORE_TOOLS == ["code_search", "code_lsp"]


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
    assert "code_lsp" in fake._HERMES_CORE_TOOLS
