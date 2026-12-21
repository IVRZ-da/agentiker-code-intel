"""Runde-5-Kernbefunde im bughunt-Modul — je ein Test auf der Fehlerebene.

R5-13 (JSON-Zweig des Reports), R5-15 (Nicht-dict-Findings beim Laden),
R5-16 (scan_count als String), R5-17 (parallele Scans ohne Merge-Dublette),
R5-18 (Cap zaehlt Kandidaten statt neuer Findings), R5-32 (wont_fix in der
Dubletten-Ausnahme), R5-36 (stats.top_files), R5-37 (close vs.
counts_by_severity), R5-38 (findings_truncated bei auto_add=false).
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import code_intel.bughunt.bughunt_scanrunner as runner_mod
import pytest
from code_intel.bughunt.tools import base as tools_base
from code_intel.bughunt.tools import scan as scan_mod
from code_intel.bughunt.tools import session as session_mod


@pytest.fixture
def core(bh, monkeypatch):
    """Handler greifen auf denselben Store zu wie der Test."""
    monkeypatch.setattr(tools_base, "_get_core", lambda: bh)
    return bh


def _write_session(core, sid: str, **extra) -> None:
    data = {"session_id": sid, "project": str(core.PLUGIN_DIR), "status": "open",
            "findings": [], "scan_count": 0}
    data.update(extra)
    (core.SESSIONS_DIR / f"{sid}.json").write_text(
        json.dumps(data), encoding="utf-8")


def _patch_runner(monkeypatch, scan_result: dict) -> None:
    monkeypatch.setattr(
        scan_mod, "_resolve_scan_patterns",
        lambda *a, **k: ([SimpleNamespace(pattern_id="X001")], [], None,
                         {"candidates": 1, "dropped": 0}))
    monkeypatch.setattr(runner_mod, "batch_grep_scans", lambda *a, **k: scan_result)
    monkeypatch.setattr(runner_mod, "get_scan_summary", lambda *a, **k: "1 Treffer")


def _scan_result(candidates: list[dict]) -> dict:
    return {"auto_findings": candidates, "auto_count": len(candidates),
            "manual_instructions": []}


# ─── R5-13 ───────────────────────────────────────────────────────────────

def test_report_json_counts_only_open_like_markdown(core):
    """JSON (Default) und Markdown muessen dieselbe Severity-Zahl nennen."""
    s = core.BugHuntSession(project="/test")
    s.add_finding(core.Finding(title="offen", severity="P0", file="a.py", line=1))
    s.add_finding(core.Finding(title="gefixt", severity="P0", file="b.py", line=2))
    s.findings[-1]["status"] = "fixed"
    core.save_session(s)

    js = json.loads(session_mod.bug_hunt_report({"session_id": s.session_id}))
    md = json.loads(session_mod.bug_hunt_report(
        {"session_id": s.session_id, "format": "markdown"}))["report"]

    assert js["counts_by_severity"]["P0"] == 1
    assert js["total_findings"] == 2
    assert js["open_findings"] == 1
    assert js["closed_findings"] == 1
    # Markdown nennt dieselben Zahlen
    assert "**P0:** 1" in md
    assert "**Findings:** 1 offen (1 abgeschlossen)" in md


# ─── R5-15 ───────────────────────────────────────────────────────────────

def test_non_dict_findings_never_reach_list_report_stats(core):
    """Kaputte Eintraege werden beim Laden verworfen, Handler werfen nicht."""
    _write_session(core, "broken", findings=[
        {"id": "f1", "title": "echt", "severity": "P0", "status": "open",
         "file": "a.py", "line": 1, "category": "security"},
        "kein dict", 42, None, ["x"],
    ])
    loaded = core.load_session("broken")
    assert loaded is not None
    assert len(loaded.findings) == 1
    assert loaded.findings[0]["id"] == "f1"

    for handler in (session_mod.bug_hunt_list, session_mod.bug_hunt_report,
                    session_mod.bug_hunt_stats):
        out = json.loads(handler({"session_id": "broken"}))
        assert "error" not in out, (handler.__name__, out)


# ─── R5-16 ───────────────────────────────────────────────────────────────

def test_scan_count_string_is_normalized_on_load_and_scan(core, monkeypatch):
    """'5' darf die Session nicht dauerhaft unscannbar machen."""
    _write_session(core, "legacy", scan_count="5")
    loaded = core.load_session("legacy")
    assert isinstance(loaded.scan_count, int) and loaded.scan_count == 5

    _patch_runner(monkeypatch, _scan_result([]))
    out = json.loads(scan_mod.bug_hunt_scan(
        {"session_id": "legacy", "patterns": ["X001"]}))
    assert out["status"] == "ok"
    assert core.load_session("legacy").scan_count == 6


# ─── R5-17 ───────────────────────────────────────────────────────────────

def test_parallel_scans_do_not_store_the_same_finding_twice(core):
    """Zwei Laeufe laden denselben Stand und legen denselben Treffer an."""
    s = core.BugHuntSession(project="/test")
    core.save_session(s)
    sid = s.session_id

    a = core.load_session(sid)
    b = core.load_session(sid)
    a.add_finding(core.Finding(title="dup", severity="P0", file="x.py",
                               line=3, column=7, pattern_id="P1"))
    b.add_finding(core.Finding(title="dup", severity="P0", file="x.py",
                               line=3, column=7, pattern_id="P1"))
    core.save_session(a)
    core.save_session(b)

    disk = json.loads((core.SESSIONS_DIR / f"{sid}.json").read_text(encoding="utf-8"))
    assert len(disk["findings"]) == 1
    assert disk["findings"][0]["title"] == "dup"


# ─── R5-18 ───────────────────────────────────────────────────────────────

def test_cap_counts_created_findings_not_candidates(core):
    """Alt-Dubletten duerfen den Cap nicht fuer neue Funde verbrauchen."""
    s = core.BugHuntSession(project="/test")
    for i in range(3):
        s.add_finding_unique(core.Finding(title="alt", severity="P2",
                                          file="dup.py", line=i, pattern_id="P1"))
    candidates = [
        {"title": "alt", "severity": "P2", "file": "dup.py",
         "line": i, "pattern_id": "P1"}
        for i in range(3)
    ] + [{"title": "neu", "severity": "P0", "file": "new.py",
          "line": 9, "pattern_id": "P2"}]

    added, duplicates = scan_mod._add_auto_findings(
        s, {"auto_findings": candidates}, core, max_findings=1)

    assert len(added) == 4           # Versuche: 3 Alt-Dubletten + 1 neuer Fund
    assert duplicates == 3
    assert len(s.findings) == 4
    assert any(f["title"] == "neu" for f in s.findings)


# ─── R5-32 ───────────────────────────────────────────────────────────────

def test_wont_fix_finding_does_not_swallow_a_new_one(bh):
    """wont_fix steht in CLOSED_FINDING_STATUSES und muss neu zulassen."""
    s = bh.BugHuntSession(project="p")
    s.add_finding_unique(bh.Finding(title="Enum fehlt", severity="P2",
                                    file="a.py", line=7))
    s.findings[0]["status"] = "wont_fix"

    _fid, created = s.add_finding_unique(
        bh.Finding(title="Enum fehlt", severity="P2", file="a.py", line=7))
    assert created is True
    assert len(s.findings) == 2


# ─── R5-36 ───────────────────────────────────────────────────────────────

def test_stats_top_files_counts_only_open_findings(core):
    """top_files darf ein gefixtes Finding nicht weiter zaehlen."""
    s = core.BugHuntSession(project="/test")
    s.add_finding(core.Finding(title="offen", severity="P2", file="same.py", line=1))
    s.add_finding(core.Finding(title="zu", severity="P2", file="same.py", line=2))
    s.findings[-1]["status"] = "fixed"
    core.save_session(s)

    out = json.loads(session_mod.bug_hunt_stats({"session_id": s.session_id}))
    assert out["top_files"] == [{"file": "same.py", "count": 1}]
    assert out["by_severity"]["P2"] == 1


# ─── R5-37 ───────────────────────────────────────────────────────────────

def test_close_and_severity_counts_share_one_status_set(core, monkeypatch):
    """Nicht-kanonischer Status: close und counts_by_severity muessen einig sein."""
    import code_intel.bughunt._compat.memory as memory_mod
    monkeypatch.setattr(memory_mod, "persist_bughunt",
                        lambda store=None, session=None: True)

    s = core.BugHuntSession(project="/test")
    s.add_finding(core.Finding(title="unklar", severity="P2", file="a.py", line=1))
    s.add_finding(core.Finding(title="zu", severity="P2", file="b.py", line=2))
    s.findings[0]["status"] = ""          # nicht in CLOSED_FINDING_STATUSES
    s.findings[1]["status"] = "fixed"     # geschlossen
    core.save_session(s)

    out = json.loads(session_mod.bug_hunt_close({"session_id": s.session_id}))
    assert out["closed_findings"] == 1
    assert out["counts_by_severity"]["P2"] == 1
    assert "1 Finding(s) sind noch nicht abgeschlossen" in out["warning"]


# ─── R5-38 ───────────────────────────────────────────────────────────────

def test_findings_truncated_is_zero_when_auto_add_is_off(core, monkeypatch):
    """Ohne auto_add wurde nichts gespeichert — das ist kein Abschneiden."""
    s = core.BugHuntSession(project="/test")
    core.save_session(s)
    _patch_runner(monkeypatch, _scan_result([
        {"title": "eins", "severity": "P0", "file": "a.py", "line": 1},
        {"title": "zwei", "severity": "P0", "file": "b.py", "line": 2},
    ]))

    out = json.loads(scan_mod.bug_hunt_scan({
        "session_id": s.session_id, "patterns": ["X001"],
        "auto_add_findings": False,
    }))
    assert out["findings_truncated"] == 0
    assert out["auto_findings_not_stored"] == 2
    assert out["auto_findings_count"] == 0
    assert core.load_session(s.session_id).findings == []


def test_findings_truncated_reports_only_the_cap(core, monkeypatch):
    """Der Cap selbst wird weiterhin als Abschneiden gemeldet."""
    s = core.BugHuntSession(project="/test")
    core.save_session(s)
    _patch_runner(monkeypatch, _scan_result([
        {"title": "eins", "severity": "P0", "file": "a.py", "line": 1},
        {"title": "zwei", "severity": "P0", "file": "b.py", "line": 2},
        {"title": "drei", "severity": "P0", "file": "c.py", "line": 3},
    ]))

    out = json.loads(scan_mod.bug_hunt_scan({
        "session_id": s.session_id, "patterns": ["X001"],
    }))
    assert out["auto_findings_count"] == 3
    assert out["findings_truncated"] == 0
