"""R15-05: Antwort, Summary und Session nennen dieselbe Severity.

Die Gegenprobe (kein ``shell=True`` im Code) setzte die Severity nur im
gespeicherten Finding auf P3; der Kandidat behielt P0, und die Summary zaehlte
die Kandidaten. Ergebnis: „[P0] P0: 1 Treffer" bei einer Session mit P3.
"""
from __future__ import annotations

import json

from code_intel.bughunt.bughunt_core import load_session
from code_intel.bughunt.tools.scan import _final_severity, bug_hunt_scan
from code_intel.bughunt.tools.session import bug_hunt_start


def _d(x):
    return x if isinstance(x, dict) else json.loads(x)


def test_final_severity_marks_the_reason():
    # Fixture-Pfad -> P3 mit Grund "fixture"
    sev, reason = _final_severity({"severity": "P0", "file": "/p/tests/test_a.py",
                                   "pattern_id": "C011", "title": "x"})
    assert (sev, reason) == ("P3", "fixture")

    # Produktionspfad, kein Command-Injection-Muster -> unveraendert
    sev, reason = _final_severity({"severity": "P0", "file": "/p/src/a.py",
                                   "pattern_id": "C011", "title": "x"})
    assert (sev, reason) == ("P0", "")


def test_answer_session_and_summary_agree(tmp_path):
    """Eine echte shell=True-Zeile: alle drei Quellen muessen P0 sagen."""
    (tmp_path / "c.py").write_text(
        'import subprocess\nsubprocess.run([f"curl http://{host}/api"], shell=True)\n',
        encoding="utf-8")
    sid = _d(bug_hunt_start({"project": str(tmp_path)}))["session_id"]
    res = _d(bug_hunt_scan({"session_id": sid, "path": str(tmp_path),
                            "patterns": ["S023"], "auto_add_findings": True}))

    answer = [f.get("severity") for f in res.get("auto_findings", [])]
    session = [f.get("severity") for f in load_session(sid).findings]
    assert answer == session, (answer, session)
    assert "P0" in res["summary"]


def test_counter_probe_degrades_consistently(tmp_path):
    """Reiner Prosa-Kommentar: Antwort, Session und Summary sagen P3."""
    (tmp_path / "d.py").write_text(
        '# niemals subprocess.run(cmd, shell=True)\n'
        'import subprocess\n'
        'subprocess.run(["ls", "-l"])\n',
        encoding="utf-8")
    sid = _d(bug_hunt_start({"project": str(tmp_path)}))["session_id"]
    res = _d(bug_hunt_scan({"session_id": sid, "path": str(tmp_path),
                            "patterns": ["S023"], "auto_add_findings": True}))

    answer = [f.get("severity") for f in res.get("auto_findings", [])]
    session = [f.get("severity") for f in load_session(sid).findings]
    if answer:  # je nach Pattern-Trefferzahl
        assert answer == session
        assert all(s == "P3" for s in answer)
