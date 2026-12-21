"""P2-Block aus Bughunt Runde 2: A4, B3, B4, B5, B6, B7, C6.

Jeder Test pinnt genau die Nahtstelle, die vorher still danebenlag.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from code_intel.bughunt import bughunt_core as core_module
from code_intel.bughunt.tools import base
from code_intel.bughunt.tools import scan as scan_tools
from code_intel.bughunt.tools import session as session_tools

PLUGIN_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def core(tmp_path, monkeypatch):
    import code_intel.bughunt.core.model as model
    import code_intel.bughunt.core.patterns as patterns
    import code_intel.bughunt.core.persistence as persistence
    import code_intel.bughunt.core.tracking as tracking

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    pattern_dir = tmp_path / "patterns"
    pattern_dir.mkdir()

    for mod in (model, persistence, patterns, tracking):
        monkeypatch.setattr(mod, "SESSIONS_DIR", sessions, raising=False)
        monkeypatch.setattr(mod, "DATA_DIR", tmp_path, raising=False)
        monkeypatch.setattr(mod, "PATTERNS_DIR", pattern_dir, raising=False)
        monkeypatch.setattr(mod, "PLUGIN_DIR", tmp_path, raising=False)

    monkeypatch.setattr(core_module, "SESSIONS_DIR", sessions, raising=False)
    monkeypatch.setattr(core_module, "PATTERNS_DIR", pattern_dir, raising=False)
    monkeypatch.setattr(core_module, "PLUGIN_DIR", PLUGIN_ROOT, raising=False)
    monkeypatch.setattr(base, "_CORE_MODULE", core_module)
    core_module.init_patterns()
    return core_module


def _call(handler, args: dict) -> dict:
    raw = handler(args)
    return json.loads(raw) if isinstance(raw, str) else raw


def _new_session(core, titles: tuple[str, ...] = ("Befund",)) -> tuple[str, list[str]]:
    session = core.BugHuntSession(project=str(core.PLUGIN_DIR))
    core.save_session(session)
    ids = []
    for title in titles:
        created = _call(session_tools.bug_hunt_finding, {
            "session_id": session.session_id, "title": title,
            "severity": "P2", "file": "x.py", "line": 1,
        })
        ids.append(created["finding_id"])
    return session.session_id, ids


# ─── A4: close persistiert den Endstand ──────────────────────────────────

def test_close_persists_final_state(core, monkeypatch):
    """A4: vor dem Tracker-Reset muss der Endstand in den Store."""
    captured = {}

    def fake_persist_bughunt(store=None, session=None):
        captured["session"] = session
        return True

    import code_intel.bughunt._compat.memory as memory_mod
    monkeypatch.setattr(memory_mod, "persist_bughunt", fake_persist_bughunt)

    sid, _ = _new_session(core)
    result = _call(session_tools.bug_hunt_close, {"session_id": sid, "summary": "fertig"})

    assert result["persisted"] is True
    payload = captured["session"].to_dict()
    assert payload["status"] == "closed"
    assert payload["summary"] == "fertig"


def test_close_reports_failed_persistence(core, monkeypatch):
    import code_intel.bughunt._compat.memory as memory_mod
    monkeypatch.setattr(memory_mod, "persist_bughunt", lambda store=None, session=None: False)
    monkeypatch.setattr(memory_mod, "backend", lambda: "fts5")

    class SpyTracker:
        """Nur reset() zaehlt; alles andere (track_file, attach) ist ein No-Op."""

        def __init__(self):
            self.resets = 0

        def reset(self):
            self.resets += 1

        def __getattr__(self, name):
            return lambda *a, **k: None

    spy = SpyTracker()
    monkeypatch.setattr(core, "get_tracker", lambda: spy)

    sid, _ = _new_session(core)
    result = _call(session_tools.bug_hunt_close, {"session_id": sid})
    assert result["persisted"] is False
    assert "fehlgeschlagen" in result["instruction"]
    # A4: ohne Write kein Reset — der Tracker bleibt fuer den Retry aktiv.
    assert "retry" in result
    assert spy.resets == 0


def test_close_resets_tracker_when_backend_is_off(core, monkeypatch):
    """Ohne Backend gibt es keinen Write zu retten — Reset muss trotzdem laufen."""
    import code_intel.bughunt._compat.memory as memory_mod
    monkeypatch.setattr(memory_mod, "persist_bughunt", lambda store=None, session=None: False)
    monkeypatch.setattr(memory_mod, "backend", lambda: "off")

    class SpyTracker:
        """Nur reset() zaehlt; alles andere (track_file, attach) ist ein No-Op."""

        def __init__(self):
            self.resets = 0

        def reset(self):
            self.resets += 1

        def __getattr__(self, name):
            return lambda *a, **k: None

    spy = SpyTracker()
    monkeypatch.setattr(core, "get_tracker", lambda: spy)

    sid, _ = _new_session(core)
    result = _call(session_tools.bug_hunt_close, {"session_id": sid})
    assert result["persisted"] is False
    assert "retry" not in result
    assert spy.resets == 1


# ─── B7: close schweigt nicht ueber offene Findings ──────────────────────

def test_close_warns_about_open_findings(core, monkeypatch):
    import code_intel.bughunt._compat.memory as memory_mod
    monkeypatch.setattr(memory_mod, "persist_bughunt", lambda store=None, session=None: True)

    sid, _ = _new_session(core, titles=("eins", "zwei"))
    result = _call(session_tools.bug_hunt_close, {"session_id": sid})

    assert "warning" in result
    assert "2 Finding(s)" in result["warning"]


def test_close_without_open_findings_has_no_warning(core, monkeypatch):
    import code_intel.bughunt._compat.memory as memory_mod
    monkeypatch.setattr(memory_mod, "persist_bughunt", lambda store=None, session=None: True)

    sid, ids = _new_session(core)
    _call(session_tools.bug_hunt_triage, {
        "session_id": sid, "finding_ids": ids, "status": "fixed"})
    result = _call(session_tools.bug_hunt_close, {"session_id": sid})
    assert "warning" not in result


# ─── B3: group_by wirkt auch im Default-Format json ──────────────────────

def test_report_json_honours_group_by(core):
    sid, _ = _new_session(core, titles=("a", "b"))
    result = _call(session_tools.bug_hunt_report, {
        "session_id": sid, "format": "json", "group_by": "status"})

    assert result["group_by"] == "status"
    assert set(result["groups"]) == {"open"}
    assert len(result["groups"]["open"]) == 2


def test_report_file_group_uses_unknown_for_empty(core):
    """B3: ein Finding ohne Datei erzeugte eine Ueberschrift '##  (1)'."""
    session = core.BugHuntSession(project=str(core.PLUGIN_DIR))
    core.save_session(session)
    _call(session_tools.bug_hunt_finding, {
        "session_id": session.session_id, "title": "ohne Datei",
        "severity": "P3", "file": "", "line": 0,
    })
    result = _call(session_tools.bug_hunt_report, {
        "session_id": session.session_id, "format": "json", "group_by": "file"})
    assert "unknown" in result["groups"]


# ─── B4: concise darf die Nutzlast nicht kuerzen ─────────────────────────

def test_concise_keeps_payload_fields():
    from code_intel.bughunt._compat import _fmt

    report = "- P1: " + ("x" * 600)
    out = _fmt.condense({"status": "ok", "report": report,
                         "content": report, "diagram": report,
                         "notes": report})
    assert out["report"] == report
    assert out["content"] == report
    assert out["diagram"] == report
    # Nicht-Nutzlastfelder werden weiterhin gekuerzt.
    assert out["notes"].endswith("\u2026")
    assert len(out["notes"]) == _fmt.CONCISE_STRING_LIMIT


# ─── B5: Pflichtparameter nicht aus Host-kwargs fuellen ──────────────────







# ─── B6: gemergtes Enum nur bei Einstimmigkeit ───────────────────────────





# ─── C6: Framework-Filter halbiert kein explizites Preset ────────────────

def test_explicit_preset_is_not_framework_filtered(core, monkeypatch):
    """C6: `all` lieferte 37 von 67, `medusa-admin` endete leer."""
    import code_intel.tools.framework_detect as fd

    class Detector:
        def __init__(self, path):
            pass

        def detect_fast(self):
            class P:
                def to_dict(self):
                    return {"frameworks": {"language": [{"name": "typescript"}]}}
            return P()

    monkeypatch.setattr(fd, "FrameworkDetector", Detector)

    from code_intel.bughunt.bughunt_patterns import resolve_preset

    expected = len(resolve_preset("all"))
    resolved, _, _, _stats = scan_tools._resolve_scan_patterns(
        [], "all", [], core, scan_path=str(PLUGIN_ROOT))
    assert len(resolved) == expected

    medusa = len(resolve_preset("medusa-admin"))
    resolved_m, _, _, _stats_m = scan_tools._resolve_scan_patterns(
        [], "medusa-admin", [], core, scan_path=str(PLUGIN_ROOT))
    assert len(resolved_m) == medusa > 0

def test_explicit_frameworks_still_filters(core):
    """C6-Nebenwirkung: eine explizit uebergebene frameworks-Liste muss filtern."""
    from code_intel.bughunt.bughunt_patterns import resolve_preset

    everything = len(resolve_preset("all"))
    resolved, fw, _, _stats = scan_tools._resolve_scan_patterns(
        [], "all", ["gibt-es-nicht-framework"], core, scan_path=str(PLUGIN_ROOT))
    assert fw == ["gibt-es-nicht-framework"]
    assert len(resolved) < everything


def test_groups_contain_ids_not_copies(core):
    """B3: groups darf die Findings nicht ein zweites Mal serialisieren."""
    sid, ids = _new_session(core, titles=("a", "b"))
    result = _call(session_tools.bug_hunt_report, {
        "session_id": sid, "format": "json", "group_by": "status"})
    grouped = result["groups"]["open"]
    assert grouped == ids
    assert all(isinstance(item, str) for item in grouped)


def test_concise_keeps_payload_list_uncut():
    from code_intel.bughunt._compat import _fmt

    items = [f"zeile {i}" for i in range(12)]
    out = _fmt.condense({"content": items, "notes": items})
    assert len(out["content"]) == 12
    assert len(out["notes"]) == _fmt.CONCISE_LIST_LIMIT
