"""Runde-7-Kernbefunde (bughunt-Kern/Store): R7-08 .. R7-17, R7-34.

Jeder Test prueft die Methode *und* den Aufrufpfad, der den Fehler sichtbar
machte. Die Regressionen laufen alle deterministisch in-process: wo echte
Parallelitaet noetig waere, wird der veraltete Stand nachgestellt, den ein
zweiter Prozess geladen haette.
"""

from __future__ import annotations

import json
import re
import sys
from types import SimpleNamespace

import code_intel.bughunt.bughunt_hooks as hooks
import code_intel.bughunt.bughunt_scanrunner as runner_mod
import pytest
from code_intel.bughunt.tools import base as tools_base
from code_intel.bughunt.tools import scan as scan_mod
from code_intel.bughunt.tools import session as session_mod

# ======================================================================
# Helfer
# ======================================================================

@pytest.fixture
def core(bh, monkeypatch):
    """Handler greifen auf denselben Store zu wie der Test."""
    monkeypatch.setattr(tools_base, "_get_core", lambda: bh)
    return bh


@pytest.fixture
def hook_core(bh, monkeypatch):
    """Hooks importieren ``from . import bughunt_core`` — hier auf bh umbiegen."""
    import code_intel.bughunt as pkg

    monkeypatch.setitem(sys.modules, "code_intel.bughunt.bughunt_core", bh)
    monkeypatch.setattr(pkg, "bughunt_core", bh, raising=False)
    hooks._AUTO_FINDING_CACHE.clear()
    yield bh
    hooks._AUTO_FINDING_CACHE.clear()


def _write_raw_session(core, sid: str, **extra) -> None:
    data = {"session_id": sid, "project": "/test", "status": "open",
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
    monkeypatch.setattr(runner_mod, "get_scan_summary", lambda *a, **k: "n Treffer")


def _scan_result(candidates: list[dict]) -> dict:
    return {"auto_findings": candidates, "auto_count": len(candidates),
            "manual_instructions": []}


def _security_result(findings: list[dict], status: str = "ok") -> str:
    return json.dumps({"status": status, "findings": {"security": findings}})


# ======================================================================
# R7-08 — paralleles add_finding_unique / scan_count
# ======================================================================

def test_r7_08_stale_snapshot_cannot_drop_a_returned_id(core, monkeypatch):
    """Prozess A speichert, Prozess B arbeitet mit dem alten (leeren) Stand.

    Die id, die der Tool-Aufruf zurueckgibt, muss auf der Platte existieren —
    und die schon zurueckgegebene id von A darf nicht verschwinden.
    """
    s = core.BugHuntSession(project="/proj")
    core.save_session(s)
    sid = s.session_id
    real_load = core.load_session

    # Prozess A: laedt leer, legt an, speichert.
    competition = core.load_session(sid)
    id_a, created_a = competition.add_finding_unique(
        core.Finding(title="Race", severity="P2", file="a.py", line=7))
    assert created_a
    core.save_session(competition)

    # Prozess B: der Tool-Pfad bekommt weiterhin seinen (jetzt veralteten) Stand.
    empty = {"session_id": sid, "project": "/proj", "findings": [], "scan_count": 0}
    monkeypatch.setattr(core, "load_session",
                        lambda _sid: core.BugHuntSession.from_dict(dict(empty)))

    out = json.loads(session_mod.bug_hunt_finding({
        "session_id": sid, "title": "Race", "severity": "P2",
        "file": "a.py", "line": 7,
    }))

    disk = real_load(sid)
    disk_ids = [f["id"] for f in disk.findings]
    assert "error" not in out, out
    assert id_a in disk_ids, "die bereits zurueckgegebene id von A wurde verdraengt"
    assert out["finding_id"] in disk_ids, "Tool gab eine id zurueck, die nicht existiert"
    assert out["finding_id"] == id_a
    assert out["created"] is False
    assert len(disk.findings) == 1


def test_r7_08_parallel_scan_count_is_added_not_max(core):
    """Zwei Prozesse laden scan_count=0, beide +1 → auf der Platte 2."""
    s = core.BugHuntSession(project="/proj")
    core.save_session(s)
    sid = s.session_id

    first = core.load_session(sid)
    second = core.load_session(sid)
    first.scan_count += 1
    core.save_session(first)
    second.scan_count += 1
    core.save_session(second)

    assert core.load_session(sid).scan_count == 2


# ======================================================================
# R7-09 — Nicht-UTF-8-Sessiondatei
# ======================================================================

def test_r7_09_non_utf8_session_is_unreadable_but_not_fatal(core):
    sid = "rob9"
    path = core.SESSIONS_DIR / f"{sid}.json"
    path.write_bytes(b'{"session_id":"rob9", "project":"\xff\xfe"}')

    # load: None statt UnicodeDecodeError
    assert core.load_session(sid) is None

    # Tool-Pfad: Fehlerantwort statt Absturz
    out = json.loads(session_mod.bug_hunt_list({"session_id": sid}))
    assert out.get("status") == "error"
    out = json.loads(scan_mod.bug_hunt_scan({"session_id": sid, "patterns": ["X001"]}))
    assert out.get("status") == "error"

    # B-05 (Runde 8): save darf den unlesbaren Altbestand nicht mehr still mit
    # einem leeren Stand ueberschreiben. R7-09 schrieb hier "Altbestand
    # verwerfen und ueberschreiben" fest — das war genau der Datenverlust,
    # den B-05 meldet. Jetzt: Abbruch mit klarer Meldung, Datei unveraendert.
    from code_intel.bughunt.core.persistence import SessionUnreadableError

    fresh = core.BugHuntSession(project="/test")
    fresh.session_id = sid
    before = path.read_bytes()
    with pytest.raises(SessionUnreadableError):
        core.save_session(fresh)
    assert path.read_bytes() == before
    assert core.load_session(sid) is None


# ======================================================================
# R7-10 — list_sessions zaehlt rohe Findings
# ======================================================================

def test_r7_10_list_sessions_uses_the_same_filter_as_load(core):
    _write_raw_session(core, "mixed", findings=[
        {"id": "f1", "title": "echt", "severity": "P2", "status": "open"},
        None, "x", 42,
    ])
    loaded = core.load_session("mixed")
    assert loaded is not None and len(loaded.findings) == 1

    entries = [e for e in core.list_sessions() if e["session_id"] == "mixed"]
    assert entries and entries[0]["findings_count"] == len(loaded.findings)


def test_r7_10_save_session_drops_non_dict_findings(core):
    s = core.BugHuntSession(project="/test")
    s.findings.append({"id": "f1", "title": "echt", "severity": "P2"})
    s.findings.extend([None, "x", 42])
    core.save_session(s)

    raw = json.loads((core.SESSIONS_DIR / f"{s.session_id}.json").read_text(encoding="utf-8"))
    assert raw["findings"] == [{"id": "f1", "title": "echt", "severity": "P2"}]
    assert core.list_sessions()[0]["findings_count"] == 1


# ======================================================================
# R7-11 — Dedupe-Cache vor dem Parsen
# ======================================================================

def test_r7_11_broken_result_does_not_poison_the_auto_finding_cache(hook_core):
    core = hook_core
    # R11-12: der Hook schreibt nur in auto-Sessions.
    s = core.BugHuntSession(project="/projA", scope="auto")
    core.save_session(s)
    core.get_tracker().start(s.session_id)

    # kaputtes Ergebnis: findings-Liste enthaelt kein Objekt
    hooks._auto_create_findings_from_security(
        json.dumps({"status": "ok", "findings": {"security": ["nope"]}}),
        {"path": "/projA"})
    assert hooks._AUTO_FINDING_CACHE == {}, "Cache wurde trotz kaputtem Ergebnis gesetzt"

    # direkt danach: gueltiges Ergebnis muss Findings anlegen
    hooks._auto_create_findings_from_security(
        _security_result([{"title": "SQLi", "severity": "HIGH",
                           "file": "a.py", "line": 1}]),
        {"path": "/projA"})
    assert len(core.load_session(s.session_id).findings) == 1


# ======================================================================
# R7-12 — status=ok + error-Feld ist kein Fehler
# ======================================================================

@pytest.mark.parametrize("payload,expected", [
    ({"status": "ok", "error": "partial failure"}, False),
    ({"status": "success", "error": "hint"}, False),
    ({"status": "error", "findings": {}}, True),
    ({"status": "failed"}, True),
    ({"error": "kaputt"}, True),           # ohne Status: error-Feld entscheidet
    ({"status": "skipped", "error": "kein Pfad"}, True),
])
def test_r7_12_error_classification(payload, expected):
    assert hooks._is_error_result(json.dumps(payload)) is expected


def test_r7_12_tool_call_with_ok_status_is_still_tracked(hook_core):
    core = hook_core
    s = core.BugHuntSession(project="/proj")
    core.save_session(s)
    tracker = core.get_tracker()
    tracker.start(s.session_id)

    hooks.on_post_tool_call(
        tool_name="bug_hunt_scan", args={"session_id": s.session_id},
        result=json.dumps({"status": "ok", "error": "partial failure",
                           "findings": {}}))
    assert len(tracker.tools_used) == 1


# ======================================================================
# R7-13 — Auto-Findings fuer fremdes Projekt
# ======================================================================

def test_r7_13_foreign_project_gets_a_named_active_session(hook_core):
    core = hook_core
    active = core.BugHuntSession(project="/projA")
    core.save_session(active)
    tracker = core.get_tracker()
    tracker.start(active.session_id)

    hooks.on_post_tool_call(
        tool_name="analysis_security", args={"path": "/projB"},
        result=_security_result([{"title": "XSS", "severity": "HIGH",
                                  "file": "b.py", "line": 2}]))

    others = [e for e in core.list_sessions()
              if e["session_id"] != active.session_id
              and e["project"] == "/projB"]
    assert len(others) == 1, core.list_sessions()
    # nicht mehr "Datei ohne Besitzer": sie ist die aktive Session
    assert tracker.active_session_id == others[0]["session_id"]
    assert others[0]["scope"] == "auto"
    assert others[0]["findings_count"] >= 1
    # die Session von A bleibt unangetastet
    assert core.load_session(active.session_id).findings == []


# ======================================================================
# R7-14 — verify-Invariante bei nicht-kanonischem Status
# ======================================================================

def test_r7_14_verify_invariant_covers_unknown_status(core):
    s = core.BugHuntSession(project="/test")
    statuses = ["open", "triaged", "in_progress", "verified",
                "fixed", "wont_fix", "false_positive", "resolved"]
    for i, st in enumerate(statuses):
        s.add_finding(core.Finding(title=f"f{i}", severity="P2",
                                   file=f"f{i}.py", line=i))
        s.findings[-1]["status"] = st
    core.save_session(s)

    open_id = next(f["id"] for f in s.findings if f["status"] == "open")
    out = json.loads(scan_mod.bug_hunt_verify(
        {"session_id": s.session_id, "finding_id": open_id}))

    total = out["total_findings"]
    assert total == 8
    assert (out["verified_findings"] + out["remaining_open"]
            + out["settled_findings"]) == total
    assert out["verified_findings"] == 2       # "open" wurde verifiziert
    assert out["remaining_open"] == 3          # triaged, in_progress, "resolved"
    assert out["other_findings"] == 1


# ======================================================================
# R7-15 — verified fiel aus der Dublettenpruefung
# ======================================================================

def test_r7_15_rescan_after_verify_creates_no_duplicate(core, monkeypatch):
    s = core.BugHuntSession(project="/test")
    core.save_session(s)
    candidate = {"title": "console.log", "severity": "P2", "category": "code-quality",
                 "file": "a.ts", "line": 3}
    _patch_runner(monkeypatch, _scan_result([candidate]))

    first = json.loads(scan_mod.bug_hunt_scan(
        {"session_id": s.session_id, "patterns": ["X001"]}))
    assert first["auto_findings_count"] == 1

    fid = core.load_session(s.session_id).findings[0]["id"]
    out = json.loads(scan_mod.bug_hunt_verify(
        {"session_id": s.session_id, "finding_id": fid}))
    assert out["finding_status"] == "verified"

    second = json.loads(scan_mod.bug_hunt_scan(
        {"session_id": s.session_id, "patterns": ["X001"]}))
    assert second["auto_findings_count"] == 0
    assert second["duplicates"] == 1
    assert len(core.load_session(s.session_id).findings) == 1


# ======================================================================
# R7-16 — counts_by_severity in list: offen wie stats/report/close
# ======================================================================

def test_r7_16_list_severity_counts_are_open_counts(core):
    s = core.BugHuntSession(project="/test")
    for i, status in enumerate(["open", "open", "fixed", "false_positive"]):
        s.add_finding(core.Finding(title=f"f{i}", severity="P1",
                                   file=f"f{i}.py", line=i))
        s.findings[-1]["status"] = status
    core.save_session(s)

    listed = json.loads(session_mod.bug_hunt_list({"session_id": s.session_id}))
    stats = json.loads(session_mod.bug_hunt_stats({"session_id": s.session_id}))

    assert listed["counts_by_severity"]["P1"] == 2
    assert listed["counts_by_severity_all"]["P1"] == 4
    assert sum(listed["counts_by_severity"].values()) == stats["by_severity"]["P1"] == 2
    assert listed["open_count"] == 2


# ======================================================================
# R7-17 — findings_truncated zaehlt Dubletten als abgeschnitten
# ======================================================================

def _candidates(unique: int, dups: int) -> list[dict]:
    cands = [{"title": f"T{i}", "severity": "P2", "file": f"f{i}.py",
              "line": i, "category": "other", "evidence": ""} for i in range(unique)]
    cands += [dict(cands[i]) for i in range(dups)]
    return cands


def _scan_with_cap(core, monkeypatch, candidates: list[dict], cap: int) -> dict:
    s = core.BugHuntSession(project="/test")
    core.save_session(s)
    _patch_runner(monkeypatch, _scan_result(candidates))
    original = scan_mod._add_auto_findings
    monkeypatch.setattr(
        scan_mod, "_add_auto_findings",
        lambda sess, res, c: original(sess, res, c, max_findings=cap))
    return json.loads(scan_mod.bug_hunt_scan(
        {"session_id": s.session_id, "patterns": ["X001"]}))


def test_r7_17_duplicates_behind_the_cap_are_not_truncated(core, monkeypatch):
    out = _scan_with_cap(core, monkeypatch, _candidates(60, 40), cap=60)
    assert out["auto_findings_count"] == 60
    assert out["duplicates"] == 40
    assert out["findings_truncated"] == 0


def test_r7_17_truncated_counts_only_new_unstored_candidates(core, monkeypatch):
    out = _scan_with_cap(core, monkeypatch, _candidates(20, 20), cap=10)
    assert out["auto_findings_count"] == 10
    assert out["duplicates"] == 20
    assert out["findings_truncated"] == 10      # 10 eindeutig neue, nicht gespeichert


# ======================================================================
# R7-34 — Report-Breakdown und Severity-Sektionen aus einer Liste
# ======================================================================

def test_r7_34_report_breakdown_sums_to_header_and_has_p4_section(core):
    s = core.BugHuntSession(project="/test")
    for i, sev in enumerate(["P0", "P1", "P2", "P3", "P4"]):
        s.add_finding(core.Finding(title=f"f{i}", severity=sev,
                                   file=f"f{i}.py", line=i))
    core.save_session(s)

    md = core.generate_markdown_report(core.load_session(s.session_id), "severity")
    assert "**Findings:** 5 offen" in md
    counts = [int(n) for n in re.findall(r"\*\*[A-Z0-9]+:\*\* (\d+)", md)]
    assert sum(counts) == 5
    assert "## P4 Findings (1)" in md
