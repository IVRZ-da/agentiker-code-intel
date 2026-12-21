"""Runde-8-Kernbefunde (bughunt-Kern): B-01 .. B-07, B-09.

Ein Test je Befund. Geprueft wird jeweils die Methode *und* der Aufrufpfad, der
den Fehler sichtbar machte — Zaehlungen ueber list/stats/report/close, der
Save-Merge einer parallelen Session, der Tool-Fehlertext, das Verify-Kommando.
B-08 liegt in bughunt_hooks.py und gehoert einer anderen Fixgruppe.

Stil siehe tests/test_bughunt/test_r7_bughunt_kern.py.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest
from code_intel.bughunt.bughunt_fix import build_fix_prompt
from code_intel.bughunt.tools import base as tools_base
from code_intel.bughunt.tools import session as session_mod

# ======================================================================
# Helfer
# ======================================================================


@pytest.fixture
def core(bh, monkeypatch):
    """Handler greifen auf denselben Store zu wie der Test."""
    monkeypatch.setattr(tools_base, "_get_core", lambda: bh)
    return bh


def _call(handler, args: dict) -> dict:
    raw = handler(args)
    return json.loads(raw) if isinstance(raw, str) else raw


def _closed_statuses(core):
    from code_intel.bughunt.core.model import CLOSED_FINDING_STATUSES
    return CLOSED_FINDING_STATUSES


def _verify_line(prompt: str) -> str:
    for line in prompt.splitlines():
        if "python3 -c" in line:
            return line.strip().strip("`").strip()
    raise AssertionError("keine Verifizierungszeile im Prompt")


def _sh() -> str:
    return shutil.which("sh") or "/bin/sh"


def _empty_snapshot(core, sid: str, project: str = "/proj"):
    """Stand, den ein zweiter Prozess vor dem Schreiben geladen haette."""
    return core.BugHuntSession.from_dict({
        "session_id": sid, "project": project, "findings": [], "scan_count": 0,
    })


# ======================================================================
# B-01 — findings_count normalisiert Severities wie der Report
# ======================================================================

def test_b01_findings_count_counts_every_severity(core, monkeypatch):
    """12 Findings: alle Status, P4, kleingeschrieben, ohne severity.

    Vorher zaehlte findings_count nur exakte SEVERITY_VALUES — P4, "p2" und
    None fielen heraus, die Breakdown-Summe lag unter der Zahl der offenen
    Findings. Markdown (severity_buckets) und JSON (findings_count) muessen
    fuer dieselbe Session dieselbe Zahl nennen.
    """
    # A4: close persistiert in shared.memory — hier nicht relevant.
    import code_intel.bughunt._compat.memory as memory_mod
    monkeypatch.setattr(memory_mod, "persist_bughunt",
                        lambda store=None, session=None: True)

    closed = _closed_statuses(core)
    rows = [
        ("open", "P0"), ("triaged", "P1"), ("in_progress", "P2"),
        ("fixed", "P2"), ("verified", "P1"), ("false_positive", "P2"),
        ("wont_fix", "P3"), ("open", "P4"), ("open", "p2"),
        ("open", None), ("open", "INFO"), ("resolved", "P1"),
    ]
    s = core.BugHuntSession(project="/test")
    for i, (status, severity) in enumerate(rows):
        s.add_finding(core.Finding(title=f"f{i}", severity=severity or "P3",
                                   file=f"f{i}.py", line=i))
        s.findings[-1]["status"] = status
        if severity is None:
            s.findings[-1]["severity"] = None
    assert len(s.findings) == 12
    open_count = sum(1 for f in s.findings if f["status"] not in closed)
    # B-02: verified ist bestaetigt, aber ungefixt → offen (9, nicht 8).
    assert open_count == 9

    counts = s.findings_count(only_open=True)
    assert sum(counts.values()) == open_count
    assert counts["P0"] == 1
    assert counts["P1"] == 3          # triaged + verified + resolved
    assert counts["P2"] == 2          # in_progress + "p2"
    assert counts["P3"] == 1          # severity fehlt → P3
    assert counts["P4"] == 1          # unbekannter Wert: eigener Schluessel
    assert counts["INFO"] == 1
    core.save_session(s)

    listed = _call(session_mod.bug_hunt_list, {"session_id": s.session_id})
    stats = _call(session_mod.bug_hunt_stats, {"session_id": s.session_id})
    report = _call(session_mod.bug_hunt_report, {"session_id": s.session_id})
    closed_out = _call(session_mod.bug_hunt_close, {"session_id": s.session_id})

    numbers = {
        "model": sum(counts.values()),
        "list": sum(listed["counts_by_severity"].values()),
        "stats": sum(stats["by_severity"].values()),
        "report": sum(report["counts_by_severity"].values()),
        "close": sum(closed_out["counts_by_severity"].values()),
        "markdown": open_count,
    }
    assert set(numbers.values()) == {open_count}, numbers
    assert listed["counts_by_severity"]["P4"] == 1
    assert stats["by_severity"]["P4"] == 1

    md = core.generate_markdown_report(s, "severity")
    assert f"**Findings:** {open_count} offen" in md
    for sev, number in counts.items():
        if number:
            assert f"**{sev}:** {number}" in md
    md_numbers = [int(m.group(1)) for m in
                  (re.search(r"\*\*(?:P\d+|INFO):\*\* (\d+)", line)
                   for line in md.splitlines() if line.startswith("- ")) if m]
    assert sum(md_numbers) == open_count


# ======================================================================
# B-02 — verified ist bestaetigt, aber ungefixt
# ======================================================================

def test_b02_verified_stays_open_and_stays_in_dedupe(core):
    from code_intel.bughunt.core.model import (
        CLOSED_FINDING_STATUSES,
        DEDUPE_HISTORY_STATUSES,
        is_same_finding,
    )

    assert "verified" not in CLOSED_FINDING_STATUSES
    assert "verified" not in DEDUPE_HISTORY_STATUSES

    s = core.BugHuntSession(project="/test")
    fid, _ = s.add_finding_unique(
        core.Finding(title="bestaetigt", severity="P1", file="a.py", line=3))
    s.findings[0]["status"] = "verified"
    core.save_session(s)

    stats = _call(session_mod.bug_hunt_stats, {"session_id": s.session_id})
    assert stats["open"] == 1, "ein verifizierter Fehler ist nicht abgeschlossen"
    assert stats["closed"] == 0
    assert stats["by_severity"]["P1"] == 1
    assert s.findings_count(only_open=True)["P1"] == 1

    # Re-Scan darf keine zweite Kopie anlegen (verified bleibt Dedupe-Historie
    # im Sinne von is_same_finding: es ist weiter Teil des Inhaltsvergleichs).
    assert is_same_finding(
        s.findings[0],
        {"id": "other", "title": "bestaetigt", "severity": "P1",
         "file": "a.py", "line": 3, "pattern_id": "", "status": "open"},
    ) is True
    same_id, created = s.add_finding_unique(
        core.Finding(title="bestaetigt", severity="P1", file="a.py", line=3))
    assert created is False
    assert same_id == fid
    assert len(s.findings) == 1


# ======================================================================
# B-03 — Feld-Merge statt ganzem Platten-Dict
# ======================================================================

def test_b03_merge_lifts_severity_and_fills_fields(core):
    """Ein paralleler Prozess speichert denselben Fund reicher → Merge.

    Der Platten-Eintrag behaelt die id (R7-08), aber Severity wird auf den
    schwereren Wert gehoben und evidence/description/suggested_fix/notes des
    Zwillings gehen nicht verloren.
    """
    s = core.BugHuntSession(project="/proj")
    core.save_session(s)
    sid = s.session_id
    id_a, _ = s.add_finding_unique(
        core.Finding(title="inj", severity="P2", file="a.py", line=4))
    core.save_session(s)

    stale = _empty_snapshot(core, sid)
    twin = core.Finding(title="inj", severity="P0", file="a.py", line=4,
                        evidence="eval(user_input)", description="User-Eingabe",
                        suggested_fix="ast.literal_eval")
    twin.notes = "von Prozess B"
    id_b, created = stale.add_finding_unique(twin)
    assert created is True
    core.save_session(stale)

    disk = core.load_session(sid)
    assert len(disk.findings) == 1, "derselbe Fund darf nur einmal existieren"
    finding = disk.findings[0]
    assert finding["id"] == id_a, "die Platten-id bleibt beim Merge erhalten"
    assert finding["severity"] == "P0", "Severity-Eskalation ging verloren"
    assert finding["evidence"] == "eval(user_input)"
    assert finding["description"] == "User-Eingabe"
    assert finding["suggested_fix"] == "ast.literal_eval"
    assert "von Prozess B" in finding["notes"]
    assert id_b in finding["merged_from"]


def test_b03_tool_response_makes_the_merge_visible(core, monkeypatch):
    s = core.BugHuntSession(project="/proj")
    core.save_session(s)
    sid = s.session_id
    s.add_finding_unique(core.Finding(title="inj", severity="P2", file="a.py", line=4))
    core.save_session(s)
    real_load = core.load_session

    monkeypatch.setattr(core, "load_session",
                        lambda _sid: _empty_snapshot(core, sid))
    out = _call(session_mod.bug_hunt_finding, {
        "session_id": sid, "title": "inj", "severity": "P1",
        "file": "a.py", "line": 4, "evidence": "boom",
    })

    assert "error" not in out, out
    assert out["merged"] is True
    assert out["merged_from"], out
    assert out["duplicate"] is True
    disk = real_load(sid)
    assert len(disk.findings) == 1
    assert disk.findings[0]["severity"] == "P1"
    assert disk.findings[0]["evidence"] == "boom"


# ======================================================================
# B-04 — int(inf) darf die Session nicht toeten
# ======================================================================

def test_b04_infinite_scan_count_does_not_kill_the_session(core):
    s = core.BugHuntSession(project="/test")
    core.save_session(s)
    sid = s.session_id
    path = core.SESSIONS_DIR / f"{sid}.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["scan_count"] = float("inf")
    path.write_text(json.dumps(raw), encoding="utf-8")

    loaded = core.load_session(sid)
    assert loaded is not None, "OverflowError aus int(inf) machte die Session tot"
    assert loaded.scan_count == 0

    # Speichern und die Tools muessen ebenfalls weiter funktionieren.
    core.save_session(loaded)
    out = _call(session_mod.bug_hunt_stats, {"session_id": sid})
    assert "error" not in out, out
    assert core.load_session(sid).scan_count == 0


# ======================================================================
# B-05 — korrupte Session: unlesbar ≠ nicht gefunden, nicht ueberschreiben
# ======================================================================

def test_b05_corrupt_session_is_reported_and_not_overwritten(core):
    from code_intel.bughunt.core.persistence import SessionUnreadableError

    sid = "corruptb05"
    path = core.SESSIONS_DIR / f"{sid}.json"
    path.write_bytes(b'{"session_id": "corruptb05", \xff\xfe')
    before = path.read_bytes()

    broken = _call(session_mod.bug_hunt_list, {"session_id": sid})
    assert broken.get("status") == "error"
    assert "unlesbar" in broken["error"]
    assert "nicht gefunden" not in broken["error"]

    missing = _call(session_mod.bug_hunt_list, {"session_id": "fehltb05"})
    assert missing.get("status") == "error"
    assert "nicht gefunden" in missing["error"]

    fresh = core.BugHuntSession(project="/test")
    fresh.session_id = sid
    with pytest.raises(SessionUnreadableError):
        core.save_session(fresh)
    assert path.read_bytes() == before, "der Altbestand wurde ueberschrieben"
    assert core.load_session(sid) is None


# ======================================================================
# B-06 — Verify-Kommando loest relative Pfade gegen project_root auf
# ======================================================================

def test_b06_verify_command_uses_the_resolved_project_path(tmp_path):
    target = tmp_path / "src" / "mod.py"
    target.parent.mkdir()
    target.write_text("x = 1\n", encoding="utf-8")

    prompt = build_fix_prompt({"file": "src/mod.py", "line": 1, "title": "t"},
                              None, project_root=str(tmp_path))
    line = _verify_line(prompt)

    assert str(target.resolve()) in line
    assert "open('src/mod.py')" not in line
    # cwd bewusst fremd: der Befehl darf nicht vom Arbeitsverzeichnis abhaengen.
    proc = subprocess.run([_sh(), "-c", line], cwd="/",
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr


# ======================================================================
# B-07 — Projektname entwertet die Pfad-Warnung nicht
# ======================================================================

def test_b07_project_name_does_not_trigger_the_path_warning(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # "ivory-green" ist ein Name, kein Verzeichnis: keine Warnung.
    prompt = build_fix_prompt({"file": "/etc/passwd", "line": 1, "title": "t"},
                              None, project_root="ivory-green")
    assert "Pfad-Warnung" not in prompt

    # Ein echter Projektordner warnt weiterhin vor einem Ausreisser.
    project = tmp_path / "proj"
    project.mkdir()
    outside = build_fix_prompt({"file": "/etc/passwd", "line": 1, "title": "t"},
                               None, project_root=str(project))
    assert "Pfad-Warnung" in outside


# ======================================================================
# B-09 — Docstring von is_same_finding beschreibt die tatsaechliche Regel
# ======================================================================

def test_b09_is_same_finding_docstring_matches_the_code(core):
    from code_intel.bughunt.core.model import is_same_finding

    doc = is_same_finding.__doc__ or ""
    assert "beide offen" not in doc, "Docstring behauptete noch 'beide offen'"
    assert "DEDUPE_HISTORY_STATUSES" in doc
    assert "verified" in doc

    base = {"title": "t", "file": "a.py", "line": 1, "pattern_id": "P1"}
    assert is_same_finding({**base, "status": "verified"},
                           {**base, "id": "x", "status": "open"}) is True
    assert is_same_finding({**base, "status": "fixed"},
                           {**base, "id": "y", "status": "open"}) is False
