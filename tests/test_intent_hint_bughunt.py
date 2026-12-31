"""bughunt-Trigger (t15): Intent-Tabelle + Prompt-Workflow-Zeile."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest


@pytest.fixture(scope="module", autouse=True)
def _dispatcher_surface():
    """t2 (0.6.176): Default ist die Einzel-Tool-Flaeche; diese Tests pruefen die
    Dispatcher-Flaeche -> Namespace-Modus an, Katalog-Cache davor/danach leer."""
    import os as _os

    import code_intel.namespaces as _ns

    _prev = _os.environ.get("CODE_INTEL_NAMESPACES")
    _os.environ["CODE_INTEL_NAMESPACES"] = "1"
    _ns.reset_catalog()
    yield
    _ns.reset_catalog()
    if _prev is None:
        _os.environ.pop("CODE_INTEL_NAMESPACES", None)
    else:
        _os.environ["CODE_INTEL_NAMESPACES"] = _prev


PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


def _hooks():
    return importlib.import_module("code_intel.hooks")


class _Ctx:
    def __init__(self):
        self.sections: dict[str, str] = {}

    def register_system_prompt_section(self, section_id: str, text: str) -> None:
        self.sections[section_id] = text


HIT_PHRASES = [
    "mach einen bug hunt im repo",
    "bitte bughunt starten",
    "Bughunt?",
    "auditiere das modul",
    "finde bugs in app.py",
    "finde fehler in der klasse",
    "mach ein code audit",
    "sicherheitsaudit der api",
    "prüfe den branch auf bugs",
]

NEG_PHRASES = [
    "wie spät ist es",
    "bitte committe die änderungen",
    "wo ist die funktion foo",
    "zeig mir die aufrufer von bar",
]


class TestIntentTrigger:
    @pytest.mark.parametrize("msg", HIT_PHRASES)
    def test_bughunt_intent_hits(self, msg):
        hint = _hooks()._intent_ops_hinweis(msg)
        assert "bughunt op=" in hint, f"{msg!r} -> {hint!r}"
        assert "start" in hint and "scan" in hint
        assert "triage" in hint and "report" in hint

    @pytest.mark.parametrize("msg", NEG_PHRASES)
    def test_unrelated_intents_do_not_trigger_bughunt(self, msg):
        hint = _hooks()._intent_ops_hinweis(msg)
        assert "bughunt" not in hint, f"{msg!r} -> {hint!r}"

    def test_other_intents_still_work(self):
        hint = _hooks()._intent_ops_hinweis("wer benutzt foo")
        assert "code_lsp op=references" in hint
        assert "bughunt" not in hint


class TestPromptSection:
    def test_bughunt_workflow_in_prompt(self):
        init = importlib.import_module("code_intel")
        ctx = _Ctx()
        init._register_steering_section(ctx)
        text = ctx.sections.get(init._STEERING_SECTION_ID, "")
        assert "bughunt op=start" in text
        for step in ("scan", "triage", "verify", "fix", "report"):
            assert step in text
