"""R14-06 + R14-07: Scan-Vertraege (geschlossene Session, Pfad-Ehrlichkeit).

R14-06: `bug_hunt_scan` mit auto_add_findings=true umging den Closed-Guard des
Finding-Handlers und legte Befunde in einer geschlossenen Session ab.
R14-07: Eine Datei als Scan-Pfad lief durch und meldete "keine Treffer"; der
effektive Pfad (inkl. stillem Fallback auf session.project) stand nirgends.
"""
from __future__ import annotations

import json

import pytest
from code_intel.bughunt.tools.scan import bug_hunt_scan
from code_intel.bughunt.tools.session import bug_hunt_close, bug_hunt_list, bug_hunt_start


def call(handler, args):
    out = handler(args)
    return json.loads(out) if isinstance(out, str) else out


@pytest.fixture
def project(tmp_path):
    (tmp_path / "a.py").write_text("print('x')\nprint('y')\n", encoding="utf-8")
    return tmp_path


def test_closed_session_takes_no_auto_findings(project):
    start = call(bug_hunt_start, {"project": str(project)})
    sid = start["session_id"]
    call(bug_hunt_close, {"session_id": sid})

    result = call(bug_hunt_scan, {
        "session_id": sid, "path": str(project),
        "patterns": ["C007"], "auto_add_findings": True,
    })

    assert result.get("status") == "error"
    assert "geschlossen" in json.dumps(result, ensure_ascii=False)
    assert call(bug_hunt_list, {"session_id": sid})["findings"] == []


def test_open_session_still_takes_findings(project):
    sid = call(bug_hunt_start, {"project": str(project)})["session_id"]
    result = call(bug_hunt_scan, {
        "session_id": sid, "path": str(project), "patterns": ["C007"],
    })
    assert result.get("status") != "error"
    assert result["auto_findings_count"] >= 1


def test_closed_session_allows_readonly_scan(project):
    """Ohne auto_add ist der Scan eine Analyse — er darf auch geschlossen laufen."""
    sid = call(bug_hunt_start, {"project": str(project)})["session_id"]
    call(bug_hunt_close, {"session_id": sid})
    result = call(bug_hunt_scan, {
        "session_id": sid, "path": str(project),
        "patterns": ["C007"], "auto_add_findings": False,
    })
    assert result.get("status") != "error"
    assert result["auto_findings_not_stored"] >= 1


def test_file_as_scan_path_is_rejected(project):
    sid = call(bug_hunt_start, {"project": str(project)})["session_id"]
    result = call(bug_hunt_scan, {
        "session_id": sid, "path": str(project / "a.py"), "patterns": ["C007"],
    })
    assert result.get("status") == "error"
    assert "Datei" in result.get("error") or "Datei" in json.dumps(result)


def test_allow_file_is_gone_and_does_not_open_the_door(project):
    """R16-06: der Opt-in ``allow_file`` war nie im Schema und ist entfernt.

    Ein direkt uebergebenes ``allow_file=True`` darf die Datei-Pruefung nicht
    mehr umgehen — sonst waere der Parameter ein unsichtbarer Hintereingang.
    """
    sid = call(bug_hunt_start, {"project": str(project)})["session_id"]
    result = call(bug_hunt_scan, {
        "session_id": sid, "path": str(project / "a.py"),
        "patterns": ["C007"], "allow_file": True,
    })
    assert result.get("status") == "error"
    assert "Datei" in json.dumps(result)


def test_effective_scan_path_is_reported(project):
    sid = call(bug_hunt_start, {"project": str(project)})["session_id"]

    with_arg = call(bug_hunt_scan, {
        "session_id": sid, "path": str(project), "patterns": ["C007"],
    })
    assert with_arg["scan_path"] == str(project)
    assert with_arg["scan_path_source"] == "arg"

    from_session = call(bug_hunt_scan, {"session_id": sid, "patterns": ["C007"]})
    assert from_session["scan_path"] == str(project)
    assert from_session["scan_path_source"] == "session_project"
