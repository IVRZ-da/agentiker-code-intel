"""R12-02/03: Fehler bei optionaler Anreicherung sind im Ergebnis sichtbar.

Vorher: ``except Exception: pass`` bei timeline, git_blame und risk_score.
Jetzt: ``timeline_error`` / ``git_blame_error`` / ``risk_error`` im Ergebnis.
"""

from __future__ import annotations

import importlib
import json

from code_intel.bughunt.tools import history


def _payload(out: str) -> dict:
    data = json.loads(out)
    return data.get("data", data) if isinstance(data, dict) else data


def test_history_blame_error_is_reported(monkeypatch):
    core = importlib.import_module("code_intel.bughunt.bughunt_core")
    monkeypatch.setattr(core, "list_sessions", lambda **kw: [])

    def boom(tool, **kw):
        raise RuntimeError("blame kaputt")

    monkeypatch.setattr(history.base, "_call_tool", boom)
    monkeypatch.setattr(history.base, "_get_core", lambda: core)

    out = history.bug_hunt_history({"path": "/some/file.py"})
    body = _payload(out)
    text = json.dumps(body)
    assert "git_blame_error" in text, text
    assert "blame kaputt" in text, text
