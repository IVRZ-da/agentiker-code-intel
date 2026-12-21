"""R14-05 + R14-16: `incomplete`/`status` sagen die Wahrheit.

R14-16: `incomplete` kam ausschliesslich aus scan_status. Ein Cap, der 18.618
von 19.118 Treffern verwarf, meldete `incomplete: false` und `status: ok`.
R14-05: uebersprungene code_intel-Scans landeten nur als Prosa in scan_notes.
"""
from __future__ import annotations

import json

import pytest
from code_intel.bughunt import bughunt_scanrunner as runner
from code_intel.bughunt.tools.scan import bug_hunt_scan
from code_intel.bughunt.tools.session import bug_hunt_start


def call(handler, args):
    out = handler(args)
    return json.loads(out) if isinstance(out, str) else out


@pytest.fixture
def project(tmp_path):
    for i in range(3):
        (tmp_path / f"m{i}.py").write_text(f"print('treffer {i}')\n", encoding="utf-8")
    return tmp_path


def test_truncation_marks_incomplete_and_partial(project, monkeypatch):
    from code_intel.bughunt.tools import scan as scan_mod

    real = scan_mod._add_auto_findings
    monkeypatch.setattr(
        scan_mod, "_add_auto_findings",
        lambda session, result, core: real(session, result, core, max_findings=1),
    )

    sid = call(bug_hunt_start, {"project": str(project)})["session_id"]
    result = call(bug_hunt_scan, {
        "session_id": sid, "path": str(project), "patterns": ["C007"],
    })

    assert result["auto_findings_count"] == 1
    assert result["findings_truncated"] == 2
    assert result["incomplete"] is True
    assert result["status"] == "partial"
    assert result["findings_truncated_by_severity"] == {"P2": 2}
    assert "C007" in result["findings_truncated_patterns"]


def test_complete_run_stays_ok(project):
    sid = call(bug_hunt_start, {"project": str(project)})["session_id"]
    result = call(bug_hunt_scan, {
        "session_id": sid, "path": str(project), "patterns": ["C007"],
    })
    assert result["findings_truncated"] == 0
    assert result["incomplete"] is False
    assert result["status"] != "partial"


def test_skipped_code_intel_scan_lands_in_status(tmp_path, monkeypatch):
    """Ohne code_intel-Host muss das Pattern im Statuskanal stehen (R14-05)."""
    from code_intel.bughunt._compat import registry as _reg
    monkeypatch.setattr(_reg, "hermes_has_tool", lambda name: False)
    result = runner.batch_grep_scans([{
        "pattern_id": "C020",
        "name": "Todo-Finder",
        "scan_type": "code_todo_finder",
        "scan_query": "TODO",
        "severity": "P3",
        "category": "code-quality",
        "description": "offene TODOs",
    }], str(tmp_path))

    assert "C020" in result["scan_status"], result["scan_notes"]
    assert result["scan_status"]["C020"].startswith("skipped:")


def test_status_channel_reaches_the_handler(tmp_path, monkeypatch):
    """Der Skip ist im Handler-Ergebnis sichtbar (incomplete=true)."""
    from code_intel.bughunt._compat import registry as _reg
    monkeypatch.setattr(_reg, "hermes_has_tool", lambda name: False)
    sid = call(bug_hunt_start, {"project": str(tmp_path)})["session_id"]
    result = call(bug_hunt_scan, {
        "session_id": sid, "path": str(tmp_path), "patterns": ["C020"],
    })
    assert result["scan_status"].get("C020", "").startswith("skipped:")
    assert result["incomplete"] is True
