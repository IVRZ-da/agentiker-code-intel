"""R56-28/24: plugin.yaml-Vertragstexte + Bughunt-Einzeltools durch die legacy_facade.

- R56-28: Top-Level ``hooks`` nannte 3 der 7 Hooks; Kommentar beschrieb den Stand
  vor 0.6.176 ("Default = 7 Dispatcher").
- R56-24: die 14 ``bug_hunt_*``-Einzeltools (Default-Flaeche) liefen ohne
  ``legacy_facade``/``cap_output`` — ``bug_hunt_pattern {action:list}`` lieferte
  13.079 Bytes (Namespace-Pfad: 7,5 KB, status partial).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

PLUGIN_DIR = Path(__file__).resolve().parent.parent


def _manifest() -> dict:
    return yaml.safe_load((PLUGIN_DIR / "plugin.yaml").read_text(encoding="utf-8"))


def test_hooks_liste_deckt_sich_mit_provides_hooks():
    data = _manifest()
    assert set(data["hooks"]) == set(data["provides_hooks"]), (
        sorted(set(data["provides_hooks"]) - set(data["hooks"]))
    )
    assert len(data["hooks"]) == 7


def test_kommentar_beschreibt_default_flaeche():
    text = (PLUGIN_DIR / "plugin.yaml").read_text(encoding="utf-8")
    assert "Default-Betrieb (seit 0.6.176) ist die Einzeltool-Flaeche" in text
    assert "CODE_INTEL_NAMESPACES=1" in text
    assert "Default-Betrieb sind die 7 Namespace-Dispatcher" not in text


class _Ctx:
    def __init__(self):
        self.tools: dict[str, dict] = {}

    def register_tool(self, name=None, **kw):
        self.tools[name] = kw


@pytest.fixture()
def bughunt_tools(monkeypatch):
    import code_intel

    ctx = _Ctx()
    monkeypatch.setattr(code_intel, "_wrap_bughunt_response_format", lambda h: h)
    code_intel._register_bughunt(ctx)
    return ctx.tools


def test_bughunt_pattern_wird_gekappt(bughunt_tools):
    from code_intel._limits import MAX_OUTPUT_BYTES

    handler = bughunt_tools["bug_hunt_pattern"]["handler"]
    out = handler({"action": "list"})
    text = out if isinstance(out, str) else json.dumps(out)
    assert len(text.encode("utf-8")) <= MAX_OUTPUT_BYTES, len(text.encode("utf-8"))
    data = json.loads(text)
    assert data.get("status") in ("partial", "ok"), data.get("status")
    assert data.get("truncated") or data.get("status") == "partial", data


def test_bughunt_start_leeres_projekt_wird_abgelehnt(bughunt_tools):
    handler = bughunt_tools["bug_hunt_start"]["handler"]
    out = handler({"project": "   "})
    text = out if isinstance(out, str) else json.dumps(out)
    assert "error" in text.lower() or "missing" in text.lower(), text[:300]
