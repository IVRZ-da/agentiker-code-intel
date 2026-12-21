"""R14-14 + R14-15: Hook-Cap sichtbar machen, Dublettenpruefung in O(n).

R14-14: ``findings_list[:20]`` kappte Security-Treffer still — der Aufrufer
erfuhr nie, dass weitere existierten.
R14-15: die Dublettenpruefung lief fuer jeden Kandidaten linear ueber alle
bekannten Findings (O(n^2); 5,3 s bei 5000 Kandidaten).
"""
from __future__ import annotations

import json
from types import SimpleNamespace

from code_intel.bughunt import bughunt_hooks
from code_intel.bughunt.bughunt_core import BugHuntSession, save_session
from code_intel.bughunt.tools import scan


def _session(tmp_path):
    s = BugHuntSession(project=str(tmp_path))
    save_session(s)
    return s


def _candidate(i, file="a.py", line=10):
    return {
        "title": "assert als Production-Check",
        "severity": "P2",
        "category": "code-quality",
        "file": file,
        "line": line + i,
        "pattern_id": "C011",
        "evidence": "assert x",
    }


def test_dedupe_index_counts_twins(tmp_path):
    session = _session(tmp_path)
    same = _candidate(0)
    result = {"auto_findings": [dict(same), dict(same), dict(same)]}

    core = __import__("code_intel.bughunt.bughunt_core", fromlist=["x"])
    added, duplicates = scan._add_auto_findings(session, result, core)

    assert duplicates == 2
    assert len(added) == 3  # ein echter Fund + zwei Verweise auf den Zwilling


def test_fixture_count_is_reported(tmp_path):
    session = _session(tmp_path)
    result = {
        "auto_findings": [
            {**_candidate(0), "file": "tests/test_a.py"},
            {**_candidate(1), "file": "src/app.py"},
        ],
        "manual_instructions": [],
        "summary": "",
    }
    core = __import__("code_intel.bughunt.bughunt_core", fromlist=["x"])
    scan._add_auto_findings(session, result, core)

    built = scan._build_scan_result(
        session.session_id, ["C011"], [], [], result, "", None, [], 0, False)
    assert built["fixture_findings_count"] == 1


class _NoCache(dict):
    """Cache, der nie einen Lauf meldet (Zeitstempel 0 = lange her)."""

    def get(self, key, default=None):
        return 0

    def __setitem__(self, key, value):
        pass


def test_security_cap_is_reported(monkeypatch, tmp_path):
    class _Session:
        session_id = "s1"
        project = str(tmp_path)
        scope = "auto"
        status = "open"

        def __init__(self):
            self.findings = []

        def add_finding(self, f):
            self.findings.append(f)

        def to_dict(self):
            return {"session_id": self.session_id, "project": self.project,
                    "scope": "auto", "status": "open"}

    session = _Session()
    # Der Hook importiert `core` erst in der Funktion (`from . import
    # bughunt_core as core`) — gepatcht wird deshalb das Modul selbst.
    import code_intel.bughunt.bughunt_core as bc

    monkeypatch.setattr(bc, "list_sessions", lambda: [session.to_dict()])
    monkeypatch.setattr(bc, "load_session", lambda sid: session)
    monkeypatch.setattr(bc, "save_session", lambda s: None)
    monkeypatch.setattr(bc, "get_tracker", lambda: SimpleNamespace(
        active_session_id="s1", is_active=lambda: True))
    monkeypatch.setattr(bc, "Finding", lambda **kw: SimpleNamespace(**kw))
    monkeypatch.setattr(bughunt_hooks, "_AUTO_FINDING_CACHE", _NoCache())
    monkeypatch.setattr(bughunt_hooks, "_same_project", lambda a, b: True)

    findings = [
        {"severity": "HIGH", "title": f"Fund {i}", "file": "a.py", "line": i,
         "rule": "X", "description": "", "category": "security"}
        for i in range(25)
    ]
    stats = bughunt_hooks._auto_create_findings_from_security(
        json.dumps({"status": "ok", "findings": {"security": findings}}),
        {"path": str(tmp_path)})

    assert stats["candidates"] == 25
    assert stats["capped"] == 5
    assert stats["added"] == 20


def test_stats_add_up(monkeypatch, tmp_path):
    """R15-19: added + dropped + capped + rejected_verify + duplicate_title == candidates."""
    class _Session:
        session_id = "s2"
        project = str(tmp_path)
        scope = "auto"
        status = "open"

        def __init__(self):
            self.findings = []

        def add_finding(self, f):
            self.findings.append(f)

        def to_dict(self):
            return {"session_id": "s2", "project": str(tmp_path),
                    "scope": "auto", "status": "open"}

    session = _Session()
    import code_intel.bughunt.bughunt_core as bc

    monkeypatch.setattr(bc, "list_sessions", lambda: [session.to_dict()])
    monkeypatch.setattr(bc, "load_session", lambda sid: session)
    monkeypatch.setattr(bc, "save_session", lambda s: None)
    monkeypatch.setattr(bc, "get_tracker", lambda: SimpleNamespace(
        active_session_id="s2", is_active=lambda: True))
    monkeypatch.setattr(bc, "Finding", lambda **kw: SimpleNamespace(**kw))
    monkeypatch.setattr(bughunt_hooks, "_AUTO_FINDING_CACHE", _NoCache())
    monkeypatch.setattr(bughunt_hooks, "_same_project", lambda a, b: True)

    # Die Gegenprobe liest die Datei — ohne sie greift sie fail-open (True).
    (tmp_path / "a.py").write_text('import subprocess\nsubprocess.run(["ls"])\n',
                                   encoding="utf-8")
    findings = [
        # Gegenprobe verwirft diesen (Liste ohne shell=True)
        {"severity": "HIGH", "title": "Security Finding", "file": str(tmp_path / "a.py"),
         "line": 2, "rule": "S023", "description": "", "category": "security",
         "evidence": 'subprocess.run(["ls"])'},
        {"severity": "HIGH", "title": "Fund A", "file": "a.py", "line": 2,
         "rule": "X", "description": "", "category": "security"},
        {"severity": "HIGH", "title": "Fund A", "file": "a.py", "line": 3,
         "rule": "X", "description": "", "category": "security"},
    ]
    stats = bughunt_hooks._auto_create_findings_from_security(
        json.dumps({"status": "ok", "findings": {"security": findings}}),
        {"path": str(tmp_path)})

    total = (stats["added"] + stats["dropped"] + stats["capped"]
             + stats["rejected_verify"] + stats["duplicate_title"])
    assert total == stats["candidates"], stats
    assert stats["rejected_verify"] == 1
