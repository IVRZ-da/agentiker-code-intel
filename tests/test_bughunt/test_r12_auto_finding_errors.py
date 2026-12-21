"""R12-01: Auto-Finding-Fehler duerfen nicht mehr still verschwinden.

Vorher: ``except Exception: pass`` um Finding-Konstruktion und add_finding.
Jetzt: Warnung im Log mit Titel und Fehlertyp plus Sammelwarnung mit Anzahl.
"""

from __future__ import annotations

import importlib
import json
import logging

from code_intel.bughunt import bughunt_hooks


class _RaisingSession:
    """Session, deren add_finding immer scheitert."""

    def __init__(self, project="/repo-auto", scope="auto", session_id="auto1"):
        self.project = project
        self.scope = scope
        self.session_id = session_id
        self.findings = []

    def add_finding(self, _f):
        raise RuntimeError("disk full")


class _FakeTracker:
    def __init__(self, active):
        self.active_session_id = active

    def is_active(self):
        return True


def test_failing_add_finding_is_logged_not_silent(monkeypatch, caplog):
    session = _RaisingSession()
    tracker = _FakeTracker(active="auto1")

    monkeypatch.setattr(bughunt_hooks, "_AUTO_FINDING_CACHE", {})
    core = importlib.import_module("code_intel.bughunt.bughunt_core")
    monkeypatch.setattr(core, "get_tracker", lambda: tracker)
    monkeypatch.setattr(core, "list_sessions", lambda: [
        {"session_id": "auto1", "project": "/repo-auto", "status": "open", "scope": "auto"}])
    monkeypatch.setattr(core, "load_session", lambda sid: session)
    monkeypatch.setattr(core, "save_session", lambda s: s.session_id)

    result = json.dumps({"findings": {"cmd": [{
        "rule": "SQL_INJECTION", "severity": "HIGH", "title": "SQLi",
        "file": "/repo/a.py", "line": 3, "description": "x"}]}})

    with caplog.at_level(logging.WARNING, logger=bughunt_hooks.logger.name):
        bughunt_hooks._auto_create_findings_from_security(result, {"path": "/repo-auto"})

    msgs = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert any("disk full" in m for m in msgs), msgs
    assert any("verworfen" in m for m in msgs), msgs
