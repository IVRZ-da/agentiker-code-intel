"""Struktur-/Manifest-Tests fuer die bughunt-Domain in code_intel (Phase 2).

Ersetzt die Scout-Layout-Tests: die Domain lebt jetzt als 8. Dispatcher
``bughunt`` in agentiker-code-intel, mit 14 Legacy-Einzelnamen ``bug_hunt_*``.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parents[2]
BUGHUNT_DIR = PLUGIN_DIR / "bughunt"
SCHEMA_FILE = BUGHUNT_DIR / "data" / "tool_schemas.json"


class TestManifest:
    def test_plugin_yaml_has_bughunt(self):
        import yaml

        data = yaml.safe_load((PLUGIN_DIR / "plugin.yaml").read_text(encoding="utf-8"))
        assert data["name"] == "agentiker-code-intel"
        tools = data["provides_tools"]
        # t2 (0.6.176): provides_tools listet die 79 Default-Einzeltools (deferred);
        # die 8 Dispatcher-Namen erscheinen nur im Namespace-Modus (CODE_INTEL_NAMESPACES=1).
        assert "bug_hunt_start" in tools
        assert {
            "code_search", "code_symbols", "code_overview", "code_diagnostics",
        } <= set(tools)
        assert "on_session_finalize" in data["provides_hooks"]

    def test_version_present(self):
        assert (PLUGIN_DIR / "VERSION").read_text(encoding="utf-8").strip()


class TestBughuntLayout:
    @pytest.mark.parametrize("rel", [
        "bughunt_core.py", "bughunt_hooks.py", "bughunt_patterns.py",
        "bughunt_scanrunner.py", "bughunt_tools.py", "bughunt_fix.py",
        "core/model.py", "core/patterns.py", "core/persistence.py",
        "core/tracking.py", "data/patterns_data.json", "data/tool_schemas.json",
        "tools/base.py", "tools/session.py", "tools/scan.py",
        "tools/history.py", "tools/patterns.py",
    ])
    def test_file_exists(self, rel):
        assert (BUGHUNT_DIR / rel).is_file()

    def test_schemas_have_14_entries(self):
        data = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
        names = [e["name"] for e in data]
        assert len(names) == 14
        assert len(set(names)) == 14
        assert all(n.startswith("bug_hunt_") for n in names)
        assert all(e.get("handler_module") == "code_intel.bughunt.bughunt_tools" for e in data)

    def test_patterns_data_loaded(self):
        data = json.loads((BUGHUNT_DIR / "data" / "patterns_data.json").read_text(encoding="utf-8"))
        total = sum(len(v) for v in data.get("patterns", {}).values())
        assert total >= 60


class TestRegistration:
    def test_all_handlers_resolve(self):
        import importlib

        entries = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
        for entry in entries:
            mod = importlib.import_module(entry["handler_module"])
            assert callable(getattr(mod, entry["handler_name"]))

    def test_bughunt_tools_facade_exports_14(self):
        from code_intel.bughunt import bughunt_tools

        names = [n for n in dir(bughunt_tools) if n.startswith("bug_hunt_")]
        assert len(names) == 14

    def test_compat_fmt_condense_available(self):
        from code_intel.bughunt._compat import _fmt

        assert _fmt.CONCISE_STRING_LIMIT > 0
        out = _fmt.condense({"report": "x" * 600, "notes": "y" * 600})
        assert out["report"] == "x" * 600
        assert len(out["notes"]) == _fmt.CONCISE_STRING_LIMIT
